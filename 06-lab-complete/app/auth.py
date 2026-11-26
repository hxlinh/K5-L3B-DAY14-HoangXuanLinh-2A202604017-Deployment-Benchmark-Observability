"""
API Key authentication (tiêu chí 6).

  • Client gửi header  X-API-Key: <key>, key phải trùng biến môi trường AGENT_API_KEY.
  • Thiếu HOẶC sai key → 401. (Bản mẫu Part 4 trả 403 khi sai key — hợp đồng Part 6 yêu cầu 401.)
  • auto_error=False: nếu để FastAPI tự xử lý header bắt buộc, thiếu header sẽ ra 403/422
    thay vì 401, nên tự kiểm tra và tự raise 401.
"""
import hmac

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app.config import settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def verify_api_key(api_key: str | None = Security(api_key_header)) -> str:
    """Dependency cho FastAPI — dùng trong /ask: Depends(verify_api_key). Trả về key hợp lệ."""
    expected = settings.agent_api_key
    # compare_digest: so sánh thời gian hằng, không lộ "đúng được bao nhiêu ký tự đầu" qua thời gian phản hồi.
    # expected rỗng (chưa cấu hình key) → luôn từ chối.
    if not api_key or not expected or not hmac.compare_digest(api_key, expected):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid API key. Send header: X-API-Key: <key>",
            headers={"WWW-Authenticate": "APIKey"},
        )
    return api_key
