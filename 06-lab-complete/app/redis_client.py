"""
Kết nối Redis dùng chung cho rate limiter và cost guard.

  • redis.from_url() chỉ tạo connection pool, CHƯA kết nối. Kết nối thật chỉ mở ở lệnh đầu tiên,
    nên import module này không bao giờ làm app crash khi Redis chưa sẵn sàng
    (container phải khởi động được khi không có Redis — tiêu chí 1, 4).
  • Timeout ngắn: Redis chết thì /ready trả 503 trong khoảng 1 giây thay vì treo.
"""
import redis

from app.config import settings

r = redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
)


def redis_healthy() -> bool:
    """Dùng cho GET /ready: PING được → True, mọi lỗi kết nối/timeout → False."""
    try:
        return bool(r.ping())
    except redis.RedisError:
        return False
