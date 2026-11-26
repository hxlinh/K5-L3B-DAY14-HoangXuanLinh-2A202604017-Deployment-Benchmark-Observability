"""
Rate limiting (tiêu chí 7) — sliding window 60 giây, state trong Redis.

Mỗi API key có một sorted set trong Redis: member = một request, score = thời điểm (epoch giây).
  1. ZREMRANGEBYSCORE  xoá các request cũ hơn 60 giây
  2. ZADD              ghi request hiện tại
  3. ZCARD             đếm số request trong 60 giây gần nhất (đã gồm request này)
  4. EXPIRE            key tự hết hạn khi user ngừng gọi
Bốn lệnh chạy trong một MULTI/EXEC (pipeline transaction) nên các worker/instance không chen ngang nhau.

Ghi TRƯỚC rồi đếm SAU (giống cost guard ở Part 4): hai request đến cùng lúc ở hai worker nhận hai
số đếm khác nhau, không thể cùng lọt qua khi chỉ còn 1 suất. Request bị từ chối được xoá khỏi set
để không tính vào cửa sổ.

Vì state nằm trong Redis: 2 worker / nhiều instance dùng chung bộ đếm, restart agent vẫn còn.
"""
import hashlib
import time
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60


def _redis_key(api_key: str) -> str:
    # Không dùng key thô làm tên key trong Redis (ai đọc được Redis sẽ thấy secret) → băm SHA-256.
    return "ratelimit:" + hashlib.sha256(api_key.encode()).hexdigest()[:16]


def check_rate_limit(key: str) -> None:
    limit = settings.rate_limit_per_minute
    redis_key = _redis_key(key)
    now = time.time()
    member = f"{now:.6f}-{uuid.uuid4().hex[:8]}"   # duy nhất, kể cả 2 request cùng micro giây

    pipe = r.pipeline(transaction=True)
    pipe.zremrangebyscore(redis_key, 0, now - WINDOW_SECONDS)
    pipe.zadd(redis_key, {member: now})
    pipe.zcard(redis_key)
    pipe.expire(redis_key, WINDOW_SECONDS + 1)
    _, _, count, _ = pipe.execute()

    if count > limit:
        r.zrem(redis_key, member)  # request bị chặn không chiếm suất trong cửa sổ
        oldest = r.zrange(redis_key, 0, 0, withscores=True)
        retry_after = int(oldest[0][1] + WINDOW_SECONDS - now) + 1 if oldest else WINDOW_SECONDS
        raise HTTPException(
            status_code=429,
            detail={
                "error": "Rate limit exceeded",
                "limit": limit,
                "window_seconds": WINDOW_SECONDS,
                "retry_after_seconds": retry_after,
            },
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
