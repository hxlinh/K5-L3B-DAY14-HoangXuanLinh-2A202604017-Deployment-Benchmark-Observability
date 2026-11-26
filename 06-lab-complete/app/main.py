"""
Production AI Agent — Part 6 Final Project.

Endpoint:
  GET  /health   liveness  — luôn 200 khi process còn chạy (không phụ thuộc Redis)
  GET  /ready    readiness — 200 khi Redis kết nối được, 503 khi không (hoặc đang tắt)
  POST /ask      cần X-API-Key → rate limit (429) → cost guard (402) → gọi LLM → ghi chi phí

Chạy: uvicorn app.main:app --workers 2   (xem Dockerfile)
"""
import json
import logging
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import redis
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.auth import verify_api_key
from app.config import settings
from app.cost_guard import check_budget, estimate_tokens, record_cost
from app.rate_limiter import check_rate_limit
from app.redis_client import r, redis_healthy
from utils.mock_llm import ask as llm_ask


# ─────────────────────────────────────────────────────────
# Structured logging (tiêu chí 10) — mỗi dòng log là MỘT JSON object hợp lệ
# ─────────────────────────────────────────────────────────
class JsonFormatter(logging.Formatter):
    """Dựng dict rồi json.dumps CẢ dict — không ghép chuỗi (xem lỗi log ở Part 2)."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "lvl": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        # Các field truyền qua logger.info("...", extra={"fields": {...}})
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)   # traceback nằm GỌN trong 1 field
        return json.dumps(entry, ensure_ascii=False, default=str)


def _setup_logger() -> logging.Logger:
    # Logger riêng của app (không đụng root logger / logger của uvicorn) — tránh lỗi ở Part 1,
    # nơi basicConfig gọi sau một lệnh logging.warning() nên không còn tác dụng.
    log = logging.getLogger("agent")
    log.setLevel(settings.log_level)
    if not log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        log.addHandler(handler)
    log.propagate = False
    return log


logger = _setup_logger()


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    logger.log(level, event, extra={"fields": fields})


START_TIME = time.time()
_shutting_down = False


# ─────────────────────────────────────────────────────────
# Lifespan — khởi động và tắt an toàn (tiêu chí 11)
# ─────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    global _shutting_down
    # Startup: KHÔNG ping Redis ở đây — Redis chưa sẵn sàng thì app vẫn phải lên được,
    # /ready sẽ báo 503 cho tới khi kết nối được.
    log_event("startup", environment=settings.environment, version=settings.app_version,
              port=settings.port, rate_limit_per_minute=settings.rate_limit_per_minute)
    yield
    # Shutdown: uvicorn nhận SIGTERM → ngừng nhận kết nối mới → chờ request đang chạy trả lời xong
    # → MỚI chạy tới đây. Không tự đăng ký signal.signal(SIGTERM): uvicorn đã xử lý đúng
    # (xem phân tích ở Part 1 và Part 5 trong MISSION_ANSWERS.md).
    _shutting_down = True
    log_event("shutdown", uptime_seconds=round(time.time() - START_TIME, 1))
    r.close()   # đóng connection pool tới Redis
    log_event("shutdown_complete")


app = FastAPI(title="Production AI Agent", version=settings.app_version, lifespan=lifespan,
              docs_url=None if settings.environment == "production" else "/docs")


# ─────────────────────────────────────────────────────────
# Middleware: log mỗi request (1 dòng JSON) + thời gian xử lý
# ─────────────────────────────────────────────────────────
@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    ms = round((time.perf_counter() - started) * 1000, 1)
    response.headers["X-Response-Time-Ms"] = str(ms)
    log_event("request", method=request.method, path=request.url.path,
              status=response.status_code, ms=ms)
    return response


# ─────────────────────────────────────────────────────────
# Xử lý lỗi: mã lỗi rõ ràng, KHÔNG lộ stack trace cho client
# ─────────────────────────────────────────────────────────
@app.exception_handler(RequestValidationError)
async def on_validation_error(request: Request, exc: RequestValidationError):
    # loc dạng ("body", "question"); với JSON hỏng là ("body", <vị trí ký tự>) → chỉ giữ tên field
    errors = [{"field": ".".join(p for p in e["loc"][1:] if isinstance(p, str)) or "body",
               "msg": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"error": "Invalid request body", "details": errors})


@app.exception_handler(redis.RedisError)
async def on_redis_error(request: Request, exc: redis.RedisError):
    # Redis chết giữa chừng: không cho qua (bỏ qua rate limit / cost guard là nguy hiểm), báo 503.
    log_event("redis_error", logging.ERROR, path=request.url.path, error=type(exc).__name__)
    return JSONResponse(status_code=503, content={"error": "Service temporarily unavailable"},
                        headers={"Retry-After": "5"})


@app.exception_handler(Exception)
async def on_unexpected_error(request: Request, exc: Exception):
    logger.error("unhandled_error", exc_info=exc, extra={"fields": {"path": request.url.path}})
    return JSONResponse(status_code=500, content={"error": "Internal server error"})


# ─────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: str | None = Field(default=None, max_length=100)


@app.get("/health")
def health():
    """Liveness (tiêu chí 4): process còn sống là 200. KHÔNG kiểm tra Redis — Redis chết mà /health
    báo lỗi thì platform sẽ restart agent liên tục, dù restart không làm Redis sống lại."""
    return {
        "status": "ok",
        "version": settings.app_version,
        "environment": settings.environment,
        "uptime_seconds": round(time.time() - START_TIME, 1),
    }


@app.get("/ready")
def ready():
    """Readiness (tiêu chí 5): sẵn sàng nhận traffic khi Redis kết nối được và chưa bắt đầu tắt."""
    if _shutting_down:
        return JSONResponse(status_code=503, content={"ready": False, "reason": "shutting down"})
    if not redis_healthy():
        return JSONResponse(status_code=503, content={"ready": False, "reason": "redis unavailable"})
    return {"ready": True}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    """
    Thứ tự kiểm tra: rẻ trước, đắt sau — auth (Depends, chạy trước cả hàm) → rate limit → budget → LLM.

    Khai báo `def` (KHÔNG phải `async def`): mock LLM dùng time.sleep, Redis client là đồng bộ.
    FastAPI chạy hàm `def` trong threadpool nên event loop không bị chặn — điều kiện để graceful
    shutdown hoàn thành được request đang chạy (đã kiểm chứng ở Part 5: async → 1–3/5, def → 5/5).
    """
    check_rate_limit(api_key)          # 429
    check_budget()                     # 402

    started = time.perf_counter()
    answer = llm_ask(body.question)
    llm_ms = round((time.perf_counter() - started) * 1000, 1)

    input_tokens, output_tokens = estimate_tokens(body.question), estimate_tokens(answer)
    cost = record_cost(input_tokens, output_tokens)

    # Chỉ log metadata — không log nội dung câu hỏi/câu trả lời, không log API key.
    log_event("llm_call", user_id=body.user_id, question_chars=len(body.question),
              input_tokens=input_tokens, output_tokens=output_tokens,
              cost_usd=round(cost, 8), llm_ms=llm_ms)
    return {
        "question": body.question,
        "answer": answer,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens,
                  "cost_usd": round(cost, 8)},
    }
