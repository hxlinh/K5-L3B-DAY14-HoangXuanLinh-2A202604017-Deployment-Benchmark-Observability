# Deployment Information

## Public URL

https://day14-agent-h0yj.onrender.com

## Platform

**Render** (Blueprint), gói Free, region Singapore.

- Blueprint: [`06-lab-complete/render.yaml`](06-lab-complete/render.yaml) (Blueprint Path đặt là `06-lab-complete/render.yaml`, `rootDir: 06-lab-complete`).
- 2 tài nguyên được tạo từ Blueprint:
  - `day14-agent`: Web Service, `runtime: docker`, build từ [`06-lab-complete/Dockerfile`](06-lab-complete/Dockerfile) (agent Part 6), health check `/health`.
  - `day14-redis`: Key Value (tương thích Redis), chỉ truy cập nội bộ (`ipAllowList: []`).
- Gói Free tự "ngủ" sau một thời gian không có traffic; request đầu tiên sau đó có thể mất 30–60 giây để service khởi động lại.

> **Vì sao không dùng Railway:** tôi đã thử Railway trước (`railway init` + `railway add --database redis`). Ngay khi tạo, Railway khoá workspace với thông báo *"Deployment blocked: Suspicious activity — Your workspace has been restricted"* và chỉ mở khoá khi nâng lên gói trả phí. Do đó, tôi chuyển sang Render. `railway.toml` vẫn được giữ trong `06-lab-complete/` và đạt kiểm tra của `check_production_ready.py`.

## Test Commands

Đặt biến trước khi chạy (key lấy ở Render Dashboard → `day14-agent` → Environment → `AGENT_API_KEY`; không ghi key vào file trong repo):

```bash
BASE=https://day14-agent-h0yj.onrender.com
AGENT_API_KEY=<key trên Render>
```

### Self-test CP6 (mỗi lệnh chỉ in mã HTTP)

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả thật (2026-11-26):

```text
200
200
401
200
```

### Health check

```bash
curl https://day14-agent-h0yj.onrender.com/health
# {"status":"ok","version":"1.0.0","environment":"production","uptime_seconds":294.3}

curl https://day14-agent-h0yj.onrender.com/ready
# {"ready":true}
```

### API test (with authentication)

```bash
curl -X POST https://day14-agent-h0yj.onrender.com/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "What is deployment?"}'
# {"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được.","usage":{"input_tokens":4,"output_tokens":19,"cost_usd":1.2e-05}}
```

### Rate limiting (10 request / 60 giây)

```bash
for i in $(seq 1 12); do
  curl -sS -o /dev/null -w '%{http_code} ' -X POST "$BASE/ask" \
    -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"rate test"}'
done
# 200 200 200 200 200 200 200 200 429 429 429 429
#   (2 request ở các lệnh trên + 8 request này = 10, request thứ 11 trở đi bị 429)
```

### Script chấm với URL public

```bash
cd 06-lab-complete && python check_production_ready.py --public-url https://day14-agent-h0yj.onrender.com
# ✅ Public URL: GET https://day14-agent-h0yj.onrender.com/health → 200
# Result: 12/12 tiêu chí đạt · 44/44 checks passed
# 🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
```

## Environment Variables Set

Tất cả đặt trên Render qua `render.yaml`, **không** có giá trị secret nào trong code hay trong git:

| Biến | Nguồn giá trị |
|---|---|
| `AGENT_API_KEY` | `generateValue: true`: Render tự sinh chuỗi ngẫu nhiên (44 ký tự) |
| `REDIS_URL` | `fromService` → `connectionString` của Key Value `day14-redis` |
| `ENVIRONMENT` | `production` (app từ chối khởi động nếu thiếu `AGENT_API_KEY`) |
| `RATE_LIMIT_PER_MINUTE` | `10` |
| `DAILY_BUDGET_USD` | `1.0` |
| `MONTHLY_BUDGET_USD` | `10.0` |
| `LOG_LEVEL` | `INFO` |
| `PORT` | Render tự cấp; `CMD` trong Dockerfile lắng nghe theo `${PORT:-8000}` |

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
