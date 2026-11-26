# ============================================================
# Production Dockerfile — multi-stage (tiêu chí 1, 11, 12)
#
#   Stage 1 (builder): tạo virtualenv /opt/venv và cài dependencies vào đó
#   Stage 2 (runtime): image slim mới tinh, chỉ copy /opt/venv + code; chạy bằng user non-root
#
# Dùng venv thay cho `pip install --user`: copy nguyên thư mục /opt/venv sang stage 2 là chạy được
# với bất kỳ user nào, không phải xử lý PYTHONUSERBASE / quyền đọc /root/.local.
# ============================================================

# ── Stage 1: builder ─────────────────────────────────────────
FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Chỉ copy requirements.txt trước → layer cài thư viện được cache, sửa code không phải cài lại
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install -r /tmp/requirements.txt


# ── Stage 2: runtime ─────────────────────────────────────────
FROM python:3.11-slim AS runtime

# User không có quyền root: bị khai thác lỗ hổng thì kẻ tấn công cũng không có quyền root trong container
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home app

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app app/ ./app/
COPY --chown=app:app utils/ ./utils/

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

USER app

EXPOSE 8000

# Docker tự gọi /health định kỳ; fail 3 lần liên tiếp → container bị đánh dấu unhealthy.
# Dùng Python có sẵn thay vì curl (image slim không có curl).
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.getenv('PORT', '8000'), timeout=3)" || exit 1

# `sh -c` để đọc biến $PORT do Railway/Render cấp; `exec` để uvicorn THAY THẾ shell và trở thành PID 1
# → nhận trực tiếp SIGTERM khi `docker stop` / redeploy và tắt êm (không bị SIGKILL sau 10 giây).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2"]
