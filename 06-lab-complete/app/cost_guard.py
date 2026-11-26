"""
Cost guard (tiêu chí 8) — cộng dồn chi phí LLM vào Redis, vượt ngân sách → 402.

Hai bộ đếm toàn hệ thống (ngân sách LLM là tiền của người vận hành, không phải của từng user):
  cost:daily:2026-11-26   so với DAILY_BUDGET_USD
  cost:monthly:2026-11    so với MONTHLY_BUDGET_USD
Tên key chứa ngày/tháng (UTC) → sang ngày/tháng mới tự dùng key mới, bắt đầu từ 0, không cần cron.
TTL dài hơn chu kỳ một chút để Redis tự dọn key cũ.

Trình tự trong /ask:  check_budget()  →  gọi LLM  →  record_cost(...)
Chi phí thật chỉ biết SAU khi LLM trả lời (đếm token output), nên kiểm tra trước bằng số đã tiêu
và cộng sau. Hệ quả: vài request đang chạy song song lúc gần hết ngân sách có thể làm vượt một
chút (tối đa vài request), nhưng không bao giờ cho request mới chạy khi đã vượt.
"""
from datetime import datetime, timezone

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

DAILY_TTL = 2 * 24 * 3600
MONTHLY_TTL = 32 * 24 * 3600


def _keys() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return f"cost:daily:{now:%Y-%m-%d}", f"cost:monthly:{now:%Y-%m}"


def estimate_tokens(text: str) -> int:
    """Mock LLM không trả số token → ước lượng ~4 ký tự / token (xấp xỉ tokenizer của OpenAI)."""
    return max(1, len(text) // 4)


def get_spent() -> tuple[float, float]:
    daily_key, monthly_key = _keys()
    daily, monthly = r.mget(daily_key, monthly_key)
    return float(daily or 0), float(monthly or 0)


def check_budget() -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget → raise HTTPException(status_code=402)."""
    daily, monthly = get_spent()
    if daily >= settings.daily_budget_usd or monthly >= settings.monthly_budget_usd:
        raise HTTPException(
            status_code=402,
            detail={
                "error": "Budget exceeded",
                "daily_spent_usd": round(daily, 6),
                "daily_budget_usd": settings.daily_budget_usd,
                "monthly_spent_usd": round(monthly, 6),
                "monthly_budget_usd": settings.monthly_budget_usd,
            },
        )


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí của request vào tổng, trả về chi phí request."""
    cost = input_tokens / 1000 * PRICE_INPUT_PER_1K + output_tokens / 1000 * PRICE_OUTPUT_PER_1K
    daily_key, monthly_key = _keys()
    pipe = r.pipeline(transaction=True)
    pipe.incrbyfloat(daily_key, cost)       # INCRBYFLOAT atomic: nhiều worker cộng cùng lúc không mất số
    pipe.expire(daily_key, DAILY_TTL, nx=True)
    pipe.incrbyfloat(monthly_key, cost)
    pipe.expire(monthly_key, MONTHLY_TTL, nx=True)
    pipe.execute()
    return cost
