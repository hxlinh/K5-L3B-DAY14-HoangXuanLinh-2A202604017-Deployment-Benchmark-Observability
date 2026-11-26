"""
Exercise 4.4 — Cost guard lưu trong Redis.

Yêu cầu đề:
  - Mỗi user có budget $10/tháng
  - Track spending trong Redis
  - Reset đầu tháng

Khác với cost_guard.py (lưu trong RAM của process):
  - Nhiều instance / worker dùng chung một con số chi tiêu.
  - Restart hay redeploy agent không làm mất (và không reset) số đã tiêu.
"""
import os
from datetime import datetime, timezone

import redis

MONTHLY_BUDGET_USD = float(os.getenv("MONTHLY_BUDGET_USD", "10"))
KEY_TTL_SECONDS = 32 * 24 * 3600  # dài hơn 1 tháng một chút rồi Redis tự xoá key cũ

r = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)


def _month_key(user_id: str) -> str:
    # Mỗi tháng một key riêng, vd budget:alice:2026-11. Sang tháng mới → key mới, bắt đầu từ 0.
    # Đây chính là "reset đầu tháng" mà không cần cron job nào.
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    return f"budget:{user_id}:{month}"


def check_budget(user_id: str, estimated_cost: float) -> bool:
    """
    True nếu còn budget (và đã ghi nhận khoản chi), False nếu khoản chi này làm vượt budget.

    Cộng trước rồi kiểm tra sau, thay vì GET → so sánh → INCR:
      INCRBYFLOAT là lệnh atomic của Redis. Hai request đến cùng lúc sẽ nhận hai tổng khác nhau,
      nên không thể cùng "lọt" khi chỉ còn đủ tiền cho một request.
      Nếu vượt budget thì trừ lại khoản vừa cộng (rollback).
    """
    key = _month_key(user_id)
    new_total = r.incrbyfloat(key, estimated_cost)
    r.expire(key, KEY_TTL_SECONDS, nx=True)  # chỉ đặt TTL lần đầu, không gia hạn mãi
    if new_total > MONTHLY_BUDGET_USD:
        r.incrbyfloat(key, -estimated_cost)
        return False
    return True


def get_spent(user_id: str) -> float:
    return float(r.get(_month_key(user_id)) or 0)
