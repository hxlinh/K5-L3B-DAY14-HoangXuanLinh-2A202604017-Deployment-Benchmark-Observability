# Day 14 Lab — Mission Answers

> Môi trường chạy: Windows 11 + WSL2 Ubuntu, Python 3.12.16 (venv), Docker Desktop (WSL2 backend).
> Mọi output dưới đây là output thật từ máy, chạy ngày 2026-11-26.

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns trong `01-localhost-vs-production/develop/app.py`

| # | Anti-pattern | Dòng | Hậu quả |
|---|---|---|---|
| 1 | **Hardcode secret**: `OPENAI_API_KEY = "sk-..."` và `DATABASE_URL` chứa mật khẩu `password123` | 17–18 | Push lên GitHub là lộ key/mật khẩu, kể cả khi xoá sau đó vì key vẫn nằm trong lịch sử git. Muốn đổi key phải sửa code và deploy lại |
| 2 | **Ghi secret ra log**: `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` | 34 | Ai đọc được log (dev, hệ thống log tập trung, bên thứ ba) đều thấy key. Đã thấy thật trong log khi chạy: `[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this` |
| 3 | **Dùng `print()` thay vì logging có cấu trúc**, lại in nguyên văn câu hỏi và câu trả lời | 33, 38 | Không có level, timestamp, không lọc/parse được trong log aggregator; nội dung người dùng (có thể là dữ liệu cá nhân) bị ghi ra log |
| 4 | **Config cố định trong code**: `DEBUG = True`, `MAX_TOKENS = 500` | 21–22 | Muốn đổi giữa dev/staging/prod phải sửa code; debug bật sẵn trên production |
| 5 | **Không có health check** (`/health`, `/ready`) | 42–43 | Platform không biết agent còn sống hay đã treo để restart, load balancer không biết khi nào được gửi traffic vào. Kiểm tra thật: `GET /health` → `404 Not Found` |
| 6 | **`host="localhost"`** | 51 | Chỉ nhận kết nối từ chính máy đó. Trong container, traffic từ bên ngoài không vào được, cần `0.0.0.0` |
| 7 | **Port cố định `8000`** | 52 | Railway/Render cấp port qua biến `PORT`; app không đọc biến này sẽ không nhận được traffic |
| 8 | **`reload=True` khi chạy thật** | 53 | Tốn CPU để theo dõi file, có thể tự restart giữa chừng; chỉ dùng khi dev |
| 9 | **Không xử lý tắt an toàn** (không có lifespan, không dọn dẹp) | toàn file | Khi platform tắt/redeploy, request đang chạy có thể bị cắt, kết nối DB không được đóng |
| 10 | **`question` nhận qua query string, không validate** | 31 | Không giới hạn độ dài; nội dung câu hỏi nằm trong URL nên bị ghi vào access log của server/proxy. Thấy thật trong log: `"POST /ask?question=Hello HTTP/1.1"`. Gửi JSON body như `CODE_LAB.md` thì bị `422` |

### Exercise 1.2: Chạy bản develop

```text
$ curl -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 422 Unprocessable Entity          # bản develop không nhận JSON body

$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}

$ curl -i http://localhost:8000/health
HTTP/1.1 404 Not Found
```

Log server (lộ cả API key):

```text
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.
INFO:     127.0.0.1:55342 - "POST /ask?question=Hello HTTP/1.1" 200 OK
```

**Nhận xét:** app chạy được nhưng chưa sẵn sàng cho production: lộ secret, không có health check, chỉ chạy được trên localhost.

### Exercise 1.3: So sánh develop và production

Output bản production (`ENVIRONMENT=development python app.py`):

```text
POST /ask  (JSON body)  → 200 {"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock)...","model":"gpt-4o-mini"}
GET /health             → 200 {"status":"ok","uptime_seconds":3.6,"version":"1.0.0","environment":"development",...}
GET /ready              → 200 {"ready":true}

# Sau khi gửi SIGTERM (kill -TERM <pid>):
INFO:     Shutting down
INFO:     Waiting for application shutdown.
INFO:     Application shutdown complete.
INFO:     Finished server process [2314]
```

| Feature | Develop | Production | Tại sao quan trọng? |
|---|---|---|---|
| Config | Hardcode trong code (`DEBUG = True`, key, port) | Đọc từ biến môi trường qua `config.py` (`os.getenv`), có giá trị mặc định | Cùng một bản build chạy được ở dev/staging/prod chỉ bằng cách đổi env; secret không nằm trong code |
| Secrets | Key thật trong code, còn in ra log | Lấy từ env, không bao giờ log; `validate()` bắt buộc có `AGENT_API_KEY` khi `ENVIRONMENT=production` | Tránh lộ key qua git hay log; thiếu config quan trọng thì fail ngay khi khởi động thay vì lỗi lúc đang chạy |
| Health check | Không có (`/health` → 404) | `/health` (liveness) + `/ready` (readiness) | Platform dùng `/health` để biết khi nào restart, load balancer dùng `/ready` để biết khi nào gửi traffic |
| Logging | `print()`, in cả secret | `logging` với format JSON, chỉ log metadata (độ dài câu hỏi, IP) | Log JSON parse được trong Loki/Datadog; không lộ secret và nội dung người dùng |
| Shutdown | Đột ngột, không dọn dẹp | `lifespan`: tắt cờ `is_ready`, chờ request đang chạy, ghi log | Khi redeploy/scale down không làm hỏng request đang xử lý |
| Host / Port | `localhost:8000` cố định | `0.0.0.0` + `PORT` từ env | Chạy được trong container và trên cloud (platform tự cấp port) |
| Reload | `reload=True` luôn bật | Chỉ bật khi `DEBUG=true` | Production không tốn tài nguyên theo dõi file, không tự restart |
| Input | Query string, không validate | JSON body, báo lỗi rõ khi thiếu `question` | Nội dung không bị ghi vào access log; API nhất quán, dễ validate |

**Hai điểm phát hiện khi chạy bản production** (bản mẫu vẫn còn lỗi):

1. **Log JSON không xuất hiện.** Trong log chỉ có `WARNING:root:OPENAI_API_KEY not set — using mock LLM` (format mặc định), các dòng `{"event": "startup", ...}` và `agent_request` không hề in ra. Nguyên nhân: `from config import settings` chạy **trước** `logging.basicConfig(...)`. Trong `config.validate()`, `logging.warning(...)` tự gọi `basicConfig()` với format và level mặc định (WARNING), nên `basicConfig` ở `app.py` sau đó không còn tác dụng. Kết quả là log INFO bị bỏ và format JSON không được áp dụng.
2. **Việc tắt êm là nhờ uvicorn, không nhờ handler tự viết.** Khi khởi động, `uvicorn.run()` thay handler SIGTERM của app bằng handler của nó (`uvicorn/server.py`, hàm `capture_signals`, dòng 311–328 với uvicorn 0.30): nhận SIGTERM → ngừng nhận request mới → chạy phần shutdown của `lifespan` → thoát. Chỉ **sau khi** shutdown xong, uvicorn mới trả lại handler cũ và phát lại tín hiệu, nên `handle_sigterm` của app chạy ở bước cuối cùng, không làm được gì để "chờ request". Dòng `Received SIGTERM` không thấy trong log là do lỗi logging ở điểm 1 (log INFO bị bỏ). Ở Part 5, khi logging hoạt động, dòng tương ứng xuất hiện **sau** `Application shutdown complete`.

---

## Part 2: Docker

### Exercise 2.1: Đọc `02-docker/develop/Dockerfile`

1. **Base image:** `python:3.11`, bản Python **đầy đủ** dựa trên Debian (có sẵn gcc, git, header C...). Tiện nhưng rất nặng: image cuối đo được 1.67 GB.
2. **Working directory:** `/app` (`WORKDIR /app`). Mọi lệnh `COPY`, `RUN`, `CMD` sau đó đều chạy tương đối với `/app`; thư mục được tạo nếu chưa có.
3. **Vì sao `COPY requirements.txt` trước rồi mới `COPY` code:** mỗi lệnh trong Dockerfile tạo một **layer** và Docker cache từng layer. Một layer chỉ bị build lại khi nó hoặc layer phía trước thay đổi.
   - `requirements.txt` hiếm khi đổi, code đổi liên tục. Đặt `COPY requirements.txt` + `RUN pip install` lên trước thì khi chỉ sửa `app.py`, Docker dùng lại layer `pip install` đã cache, chỉ build lại từ bước `COPY app.py`. Build mất vài giây thay vì cài lại toàn bộ thư viện.
   - Nếu `COPY . .` trước thì sửa 1 dòng code cũng làm mất cache của `pip install`.
4. **`CMD` và `ENTRYPOINT`:**
   - `ENTRYPOINT` là **chương trình** container luôn chạy, khó ghi đè (phải dùng `--entrypoint`).
   - `CMD` là **lệnh/tham số mặc định**, bị thay thế khi truyền lệnh sau `docker run <image> ...`.
   - Khi dùng cả hai, `CMD` trở thành tham số mặc định cho `ENTRYPOINT`. Ví dụ `ENTRYPOINT ["uvicorn"]` + `CMD ["main:app", "--port", "8000"]`.
   - Cả hai nên viết ở **exec form** (`["python", "app.py"]`) để process là PID 1 và nhận được tín hiệu SIGTERM. Shell form (`CMD python app.py`) chạy qua `/bin/sh -c`, shell không chuyển tiếp SIGTERM nên `docker stop` phải chờ 10s rồi SIGKILL.

### Exercise 2.2: Build và chạy bản develop

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .      # 73 s
$ docker run -d -p 8000:8000 my-agent:develop

$ curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}

$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":5.4,"container":true}

$ docker exec <container> whoami
root
```

Gửi JSON body như trong `CODE_LAB.md` trả `422`, vì bản develop nhận `question` qua query string. Container develop chạy bằng **root**.

### Exercise 2.3: Multi-stage build và so sánh kích thước

- **Stage 1 (`builder`, `python:3.11-slim`):** cài `gcc`, `libpq-dev` (công cụ để biên dịch thư viện có phần C), rồi `pip install --user` vào `/root/.local`. Stage này chỉ dùng để build, **không** được deploy.
- **Stage 2 (`runtime`, `python:3.11-slim`):** bắt đầu từ một image slim **mới tinh**, chỉ `COPY --from=builder` thư mục `.local` chứa thư viện đã cài, cùng `main.py` và `utils/`. Tạo user `appuser` và chạy bằng user đó (đã kiểm tra: `whoami` → `appuser`), có `HEALTHCHECK`, CMD dạng exec form với 2 worker.
- **Vì sao nhỏ hơn:**
  1. Base `slim` thay cho bản đầy đủ: bỏ compiler, tài liệu, nhiều gói hệ thống.
  2. Mọi thứ chỉ cần lúc build (gcc, libpq-dev, apt cache, pip cache) nằm ở stage 1 và **bị bỏ lại**; image cuối chỉ chứa layer của stage 2.

Kích thước đo bằng `docker images my-agent`:

```text
IMAGE               ID             DISK USAGE   CONTENT SIZE
my-agent:advanced   19138fd775f5        240MB         57.4MB
my-agent:develop    e9ce64266104       1.67GB          426MB
```

| Image | Kích thước (`DISK USAGE`) | Byte (`docker image inspect -f '{{.Size}}'`) |
|---|---:|---:|
| Develop (`python:3.11`, single-stage) | **1.67 GB** | 1,667,771,814 |
| Production (`python:3.11-slim`, multi-stage) | **240 MB** | 239,815,443 |
| **Chênh lệch** | **giảm 85.6%** (nhỏ hơn ~7 lần) | (1,667,771,814 − 239,815,443) / 1,667,771,814 |

`DISK USAGE` là kích thước khi giải nén trên ổ đĩa; `CONTENT SIZE` là dung lượng nén khi push/pull (426 MB → 57.4 MB, giảm 86.5%). Image nhỏ hơn thì push/pull và khởi động trên cloud nhanh hơn, ít thư viện thừa hơn nên ít lỗ hổng bảo mật hơn.

### Exercise 2.4: Docker Compose stack

Chạy: `touch .env.local && docker compose -p k5-day14-docker up -d --build` (trong `02-docker/production/`).

**Sơ đồ kiến trúc:**

```text
                 Máy host / Internet
                        │  :80 (cổng duy nhất mở ra ngoài)
                        ▼
              ┌───────────────────┐
              │  nginx:alpine     │  reverse proxy, load balancer,
              │                   │  rate limit 10 r/s/IP, security headers
              └─────────┬─────────┘
                        │  proxy_pass http://agent:8000
 ┌──────────────────────┼─── network "internal" (bridge) ───────────┐
 │                      ▼                                           │
 │            ┌───────────────────┐                                 │
 │            │  agent (FastAPI)  │  :8000 (không publish ra host)  │
 │            │  appuser, 2 worker│                                 │
 │            └────┬─────────┬────┘                                 │
 │     depends_on  │         │  depends_on                          │
 │  (service_healthy)        │  (service_healthy)                   │
 │                 ▼         ▼                                      │
 │   ┌──────────────────┐  ┌──────────────────────┐                 │
 │   │ redis:7-alpine   │  │ qdrant:v1.9.0        │                 │
 │   │ :6379 cache/rate │  │ :6333 vector DB (RAG)│                 │
 │   │ volume redis_data│  │ volume qdrant_data   │                 │
 │   └──────────────────┘  └──────────────────────┘                 │
 └──────────────────────────────────────────────────────────────────┘
```

**Các service được start** (`docker compose ps`):

```text
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 7 seconds (healthy)    8000/tcp
nginx     nginx:alpine            Up 6 seconds              0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 18 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 17 seconds (healthy)   6379/tcp
```

**Chúng giao tiếp thế nào:**
- Tất cả nằm trong network `internal`. Compose có DNS nội bộ nên các service gọi nhau bằng **tên service**: trong container agent, `redis` → `172.19.0.3`, `qdrant` → `172.19.0.2`, `nginx` → `172.19.0.5`. Vì vậy `REDIS_URL=redis://redis:6379/0` dùng được.
- Thứ tự khởi động: redis và qdrant phải **healthy** trước (`depends_on: condition: service_healthy`), sau đó mới tới agent, rồi nginx. Log đúng thứ tự: `qdrant Healthy → redis Healthy → agent Started → nginx Started`.
- Chỉ nginx publish cổng ra host. Gọi thẳng `localhost:8000` từ host thì **không kết nối được**; mọi traffic phải đi qua nginx.
- Lưu ý: `main.py` bản mẫu đọc `REDIS_URL`/`QDRANT_URL` nhưng chưa thực sự kết nối; redis và qdrant ở đây để minh hoạ kiến trúc.

**Test qua Nginx:**

```text
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
{"status":"ok","uptime_seconds":5.5,"version":"2.0.0","timestamp":"2026-11-26T08:13:14.676817"}

$ curl -i -X POST http://localhost/ask -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

Header `Server: nginx` và các security header (`X-Frame-Options`...) cho thấy request thực sự đi qua Nginx.

**Phát hiện khi đọc log agent:** dòng log

```text
{"time":"2026-11-26 08:13:14,687","level":"INFO","msg":"{"event": "request", "q_len": 21}"}
```

trông giống JSON nhưng **không phải JSON hợp lệ**: `msg` chứa một chuỗi JSON khác mà dấu `"` bên trong không được escape. Format log được ghép bằng chuỗi (`'{"msg":"%(message)s"}'`) thay vì dùng `json.dumps` cho cả object, nên bất kỳ message nào có dấu `"` đều làm hỏng dòng log.

## Part 3: Cloud Deployment

> Theo lịch K5, Part 3 deploy chính agent Part 6 (`06-lab-complete/`), không deploy app mẫu trong `03-cloud-deployment/`.

### Exercise 3.1 → 3.2: Deploy lên cloud (thử Railway, nền tảng chính: Render)

- **URL:** https://day14-agent-h0yj.onrender.com
- **Nền tảng:** Render Blueprint (`06-lab-complete/render.yaml`): Web Service Docker + Key Value (Redis), gói Free. Chi tiết, lệnh test và biến môi trường: [`DEPLOYMENT.md`](DEPLOYMENT.md).
- **Ảnh:** [`screenshots/dashboard.png`](screenshots/dashboard.png), [`screenshots/running.png`](screenshots/running.png), [`screenshots/test.png`](screenshots/test.png)

**Railway (thử trước, bị chặn):** `railway init --name day14-agent` tạo project thành công, nhưng `railway add --database redis` cho ra deployment **Failed**; trang dashboard báo *"Deployment blocked: Suspicious activity — Your workspace has been restricted"*, kèm *"It can't create new resources or deploy until it upgrades to a paid plan"*. Do đó, tôi chuyển sang Render; theo `RUBRIC.md`, chọn Railway hay Render đều được tính đủ điểm deploy.

4 lệnh tự kiểm CP6 trên URL public:

```text
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"                     → 200
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"                      → 200
$ curl ... -X POST "$BASE/ask" (không có key)                                  → 401
$ curl ... -X POST "$BASE/ask" -H "X-API-Key: $AGENT_API_KEY"                  → 200
```

`python check_production_ready.py --public-url https://day14-agent-h0yj.onrender.com` → `✅ Public URL: GET .../health → 200`, `12/12 tiêu chí đạt · 44/44 checks passed`.

### Exercise 3.2 (câu hỏi): So sánh `railway.toml` và `render.yaml`

So sánh cả file mẫu trong `03-cloud-deployment/` lẫn file tôi viết cho agent Part 6 trong `06-lab-complete/`:

| Khía cạnh | `railway.toml` | `render.yaml` | Vì sao khác |
|---|---|---|---|
| Phạm vi | Cấu hình **một service**: cách build và cách chạy | **Blueprint**: khai báo **cả hạ tầng** (web service + Redis + biến môi trường + region + gói) | Railway quản lý project/database qua dashboard hoặc CLI; Render coi cả hệ thống là code (Infrastructure as Code), tạo mọi thứ từ một file |
| Định dạng | TOML, 2 bảng `[build]`, `[deploy]` | YAML, danh sách `services:` | Do mỗi nền tảng tự quy định |
| Cách build | Mẫu: `builder = "NIXPACKS"` (tự đoán Python) + `startCommand`. Của tôi: `builder = "DOCKERFILE"`, **không** có `startCommand` | Mẫu: `runtime: python` + `buildCommand` + `startCommand`. Của tôi: `runtime: docker` + `dockerfilePath` | Dùng Dockerfile thì cả hai nền tảng chạy **cùng một image** đã kiểm tra bằng `check_production_ready.py`; lệnh chạy nằm trong `CMD` của Dockerfile (đọc `$PORT`), không lặp lại ở file cấu hình |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout` | `healthCheckPath: /health` (chữ C hoa) | Cùng ý nghĩa: chỉ chuyển traffic sang bản deploy mới khi `/health` trả 200 (deploy không downtime) |
| Restart | Khai báo rõ: `restartPolicyType = "ON_FAILURE"`, tối đa 3 lần | Không có trường này, Render tự restart | Railway cho tuỳ chỉnh chính sách restart trong file |
| Biến môi trường, secret | **Không** nằm trong file. Đặt bằng `railway variables` hoặc tab Variables | Khai báo **ngay trong file**. Giá trị thường ghi thẳng (`value:`), secret thì `generateValue: true` (Render tự sinh) hoặc `sync: false` (điền tay trên dashboard) | `railway.toml` không có chỗ cho env nên không thể lỡ commit secret; `render.yaml` có nên phải dùng `generateValue`/`sync: false` để secret không nằm trong git |
| Redis | Không khai báo trong file. Thêm Redis vào project (dashboard hoặc `railway add`) rồi tham chiếu bằng biến `${{Redis.REDIS_URL}}` | Khai báo là một service (`type: keyvalue`; file mẫu dùng tên cũ `type: redis`), nối vào agent bằng `fromService: ... property: connectionString` | Cùng mục đích: `REDIS_URL` được nền tảng tự điền, không ghi tay |
| Cách deploy | `railway up` upload thư mục hiện tại (hoặc nối GitHub) | Dashboard → New → Blueprint → chọn repo GitHub; `autoDeploy: true` deploy lại mỗi lần push | Railway thân thiện CLI; Render dựa trên GitHub |
| Vị trí file | Đọc `railway.toml` ở gốc thư mục được upload → chạy `railway up` trong `06-lab-complete/` | Mặc định đọc `render.yaml` ở **gốc repo** → file của tôi nằm trong thư mục con nên phải trỏ "Blueprint path" và đặt `rootDir: 06-lab-complete` | Do repo này chứa nhiều bài, agent không nằm ở gốc |

### Exercise 3.3: Pipeline CI/CD Cloud Run (`03-cloud-deployment/production-cloud-run/`)

`cloudbuild.yaml` là pipeline 4 bước chạy nối tiếp (mỗi bước `waitFor` bước trước, một bước lỗi là dừng cả pipeline), được Cloud Build kích hoạt khi push lên nhánh `main`:
1. **test**: trong container `python:3.11-slim`, cài `requirements.txt` + pytest, chạy `pytest tests/`. Test hỏng thì không build.
2. **build**: build Docker image, gắn 2 tag `ai-agent:$COMMIT_SHA` (truy được image nào ứng với commit nào) và `:latest`, dùng `--cache-from` image `latest` cũ để tận dụng cache layer.
3. **push**: đẩy cả hai tag lên Container Registry `gcr.io/$PROJECT_ID`.
4. **deploy**: `gcloud run deploy` image đúng `$COMMIT_SHA` lên Cloud Run (`asia-southeast1`), public, `min-instances=1` (tránh cold start), tối đa 10 instance, 512 MiB / 1 CPU, timeout 60 s; `OPENAI_API_KEY` lấy từ **Secret Manager**, không ghi trong file.

`service.yaml` mô tả **cùng service đó dưới dạng khai báo** (Knative, deploy bằng `gcloud run services replace`): giữ 1–10 instance, mỗi instance tối đa 80 request đồng thời, liveness probe `GET /health` mỗi 30 s, startup probe `GET /ready` (cho tới 10 lần × 3 s trước khi coi là lỗi), secret qua `secretKeyRef`.

Nhận xét: repo không có thư mục `tests/` nên bước 1 sẽ fail nếu chạy nguyên trạng; `service.yaml` dùng image `:latest` và chữ `PROJECT_ID` cố định, nên khi dùng thật phải thay bằng project ID và nên trỏ tới tag commit để biết chính xác bản nào đang chạy.

## Part 4: API Security

Ba lớp bảo vệ, mỗi lớp chặn một kiểu rủi ro khác nhau:

| Lớp | Trả lời câu hỏi | Mã lỗi |
|---|---|---|
| Authentication (API key / JWT) | **Ai** đang gọi? Có được phép không? | 401 (403) |
| Rate limiting | Người đó gọi **nhanh** quá không? | 429 |
| Cost guard | Người đó đã tiêu **bao nhiêu tiền**? | 402 |

### Exercise 4.1: API key (`04-api-gateway/develop/app.py`)

- **Key được check ở đâu:** hàm `verify_api_key` (dòng 39–54), đọc header `X-API-Key` qua `APIKeyHeader(name="X-API-Key", auto_error=False)` (dòng 36). Hàm này được gắn vào `/ask` bằng `Depends(verify_api_key)` (dòng 70), nên FastAPI chạy nó **trước** khi vào thân hàm `ask_agent`. Sai key thì code xử lý câu hỏi không bao giờ chạy.
- **Sai key thì sao:** thiếu header → **401** `Missing API key`; có header nhưng sai → **403** `Invalid API key`. `/health` và `/` không gắn dependency nên vẫn public, để platform gọi health check được.
- **Rotate key thế nào:** key đọc từ biến môi trường `AGENT_API_KEY` (dòng 35), nên đổi key **không cần sửa code**: đặt giá trị mới trên platform (Railway/Render variables) rồi restart/redeploy. Muốn rotate không downtime thì cho phép đồng thời 2 key (cũ + mới) trong một khoảng thời gian, ví dụ `AGENT_API_KEYS=old,new`, đợi client chuyển xong rồi bỏ key cũ.
- **Điểm yếu của bản mẫu:** có giá trị mặc định `"demo-key-change-in-production"`, nên quên đặt env thì app vẫn chạy với key ai cũng biết. Ngoài ra dòng 91 `print(f"API Key: {API_KEY}")` in key ra log.

Test (chạy `AGENT_API_KEY=secret-key-123 python app.py`):

```text
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

### Exercise 4.2: JWT (`04-api-gateway/production/auth.py`)

**Luồng JWT:**

```text
1. POST /auth/token {username, password}
       → authenticate_user() so với DEMO_USERS
       → create_token(): payload {sub, role, iat, exp(+60 phút)}, ký HS256 bằng JWT_SECRET
       ← {"access_token": "eyJ..."}
2. POST /ask  + header "Authorization: Bearer eyJ..."
       → verify_token(): jwt.decode() kiểm tra chữ ký + hạn dùng
       → lấy username, role từ payload, KHÔNG cần tra database
```

Khác với API key: JWT **mang theo thông tin người dùng** (`sub`, `role`) và **tự hết hạn** (`exp`). Server chỉ cần secret để kiểm tra chữ ký, không cần lưu session (stateless). Payload chỉ được **ký**, không được **mã hoá**: ai cầm token cũng đọc được nội dung, chỉ không sửa được.

```text
$ curl -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username": "student", "password": "demo123"}'
{"access_token": "eyJhbGciOiJI...<đã che>", "token_type": "bearer", "expires_in_minutes": 60, "hint": "<đã che>"}

# Giải mã phần payload (base64) của token:
{'sub': 'student', 'role': 'user', 'iat': 1795681250, 'exp': 1795684850}     # exp - iat = 3600 s = 60 phút

$ curl -i ... /auth/token -d '{"username": "student", "password": "x"}'
HTTP/1.1 401 Unauthorized
{"detail":"Invalid credentials"}

$ curl -i -X POST http://localhost:8000/ask -d '{"question": "Explain JWT"}'                                  # không có token
HTTP/1.1 401 Unauthorized
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer abc.def.ghi" -d '{"question": "Explain JWT"}'   # token giả
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question": "Explain JWT"}'
HTTP/1.1 200 OK
x-content-type-options: nosniff
x-frame-options: DENY
{"question":"Explain JWT","answer":"Đây là câu trả lời từ AI agent (mock)...","usage":{"requests_remaining":9,"budget_remaining_usd":2.1e-05}}
```

### Exercise 4.3: Rate limiting (`04-api-gateway/production/rate_limiter.py`)

- **Thuật toán:** **sliding window log**. Mỗi user có một `deque` chứa timestamp các request; mỗi lần gọi, bỏ các timestamp cũ hơn 60 giây (dòng 39–40), nếu còn ≥ `max_requests` thì trả 429. Khác **fixed window** (đếm theo phút đồng hồ, có thể bị dồn 2× request quanh ranh giới phút) và **token bucket** (cho phép burst rồi nạp lại dần).
- **Giới hạn:** user thường **10 request/60 giây**, admin **100 request/60 giây** (dòng 86–87).
- **Bypass cho admin:** không bypass hoàn toàn. `app.py` dòng 141 chọn `rate_limiter_admin` nếu `role == "admin"` (role lấy từ JWT), tức admin có hạn mức cao hơn (100). Đã kiểm tra: tài khoản `teacher` (admin) gửi 15 request liên tiếp đều 200.
- **Hạn chế:** state nằm trong RAM của process. Chạy 2 worker/instance thì mỗi cái đếm riêng (thực tế cho phép 2× limit); restart là reset về 0. Bản production thật phải lưu trong Redis (làm ở Part 6).

Test vòng lặp 20 request với token `student` (đã dùng 1 request ở bước 4.2):

```text
req 1: HTTP/1.1 200 OK | remaining = 8
req 2: HTTP/1.1 200 OK | remaining = 7
...
req 9: HTTP/1.1 200 OK | remaining = 0
req 10: HTTP/1.1 429 Too Many Requests | {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
...
req 20: HTTP/1.1 429 Too Many Requests | {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}

# Header của response 429:
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795681312
retry-after: 59
```

Tổng cộng đúng 10 request thành công (1 + 9) rồi bị chặn. Header `Retry-After: 59` cho client biết chờ bao lâu thay vì gọi lại liên tục.

**Lỗi phát hiện trong bản mẫu:** field `budget_remaining_usd` trong response `/ask` thực chất là **số đã tiêu** (`app.py` dòng 160 trả `usage.total_cost_usd`), nên ra `2.1e-05`. Trong khi `/me/usage` trả đúng `"budget_remaining_usd": 0.999809`.

### Exercise 4.4: Cost guard với Redis

Code: [`04-api-gateway/production/cost_guard_redis.py`](04-api-gateway/production/cost_guard_redis.py)

```python
def _month_key(user_id):                        # budget:alice:2026-11
    return f"budget:{user_id}:{datetime.now(timezone.utc).strftime('%Y-%m')}"

def check_budget(user_id: str, estimated_cost: float) -> bool:
    key = _month_key(user_id)
    new_total = r.incrbyfloat(key, estimated_cost)      # cộng trước, atomic
    r.expire(key, 32 * 24 * 3600, nx=True)              # TTL chỉ đặt lần đầu
    if new_total > MONTHLY_BUDGET_USD:                  # $10, đọc từ env
        r.incrbyfloat(key, -estimated_cost)             # vượt → hoàn lại
        return False
    return True
```

**Cách làm:**
1. **Lưu trong Redis, không trong RAM:** mọi worker/instance dùng chung một con số, restart không mất.
2. **Reset đầu tháng bằng tên key:** key chứa tháng (`budget:alice:2026-11`). Sang tháng 12 thì code tự dùng key `...:2026-12` bắt đầu từ 0, không cần cron job. TTL 32 ngày để Redis tự dọn key tháng cũ.
3. **Atomic, tránh race condition:** lời giải gợi ý trong `CODE_LAB.md` làm `GET` → so sánh → `INCRBYFLOAT`. Nếu 2 request đến cùng lúc khi còn $0.5, cả hai cùng `GET` thấy đủ tiền và cùng được cho qua, làm vượt budget. Bản này dùng `INCRBYFLOAT` trước: Redis xử lý tuần tự nên mỗi request nhận một tổng khác nhau; request nào làm tổng vượt budget thì tự trừ lại và bị từ chối.
4. Trong API: `check_budget(...) == False` → `HTTPException(402)`.

**Test thật với Redis (`redis:7-alpine` tạm thời):**

```text
Test 1: chi tiêu tuần tự, budget $10, mỗi lần $3
  lần 1: cho phép | đã tiêu = $3.00
  lần 2: cho phép | đã tiêu = $6.00
  lần 3: cho phép | đã tiêu = $9.00
  lần 4: TỪ CHỐI (402) | đã tiêu = $9.00          ← 9 + 3 > 10, đã hoàn lại $3
  lần 5: TỪ CHỐI (402) | đã tiêu = $9.00
  key = budget:alice:2026-11, TTL = 2764800 s (~32.0 ngày)
Test 2: user khác có budget riêng
  bob $3: True | alice vẫn $9.00
Test 3: 50 request song song, mỗi request $0.5 (chỉ đủ tiền cho 20)
  cho phép = 20, từ chối = 30, đã tiêu = $10.00   ← không vượt budget dù chạy song song
Test 4: restart app (process Python mới) — số đã tiêu vẫn còn trong Redis
  alice = $9.00
```

**Vì sao cần cả rate limit lẫn cost guard:** rate limit bảo vệ **tốc độ** (chống spam, giữ server không quá tải), còn cost guard bảo vệ **tiền**. Một user gọi đúng 10 request/phút suốt cả ngày không bao giờ bị rate limit chặn (14,400 request/ngày), nhưng nếu mỗi request dùng prompt dài thì vẫn có thể đốt hết ngân sách LLM. Ngược lại, cost guard không ngăn được spam các request rẻ làm nghẽn server.

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks (`05-scaling-reliability/develop/app.py`)

Bản develop đã có sẵn hai endpoint:

- **`/health` (liveness, dòng 104–144):** "process còn sống không?". Trả 200 kèm uptime, version, và kiểm tra RAM qua `psutil` (`degraded` nếu dùng > 90%). Platform gọi định kỳ; không trả 200 hoặc timeout → **restart container**.
- **`/ready` (readiness, dòng 147–168):** "đã sẵn sàng nhận traffic chưa?". Trả 503 khi `_is_ready = False`, tức đang khởi động hoặc đang shutdown. Load balancer thấy 503 thì **ngừng gửi traffic** vào instance đó, nhưng không restart nó.

Khác biệt quan trọng: nếu Redis chết mà `/health` cũng trả lỗi, platform sẽ restart agent liên tục, dù restart không giúp Redis sống lại. Vì vậy phụ thuộc bên ngoài (Redis, DB) chỉ nên kiểm tra ở `/ready`, còn `/health` chỉ phản ánh bản thân process.

```text
$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":2.8,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T08:38:14.109912+00:00","checks":{"memory":{"status":"ok","used_percent":25.3}}}

$ curl -i http://localhost:8000/ready
HTTP/1.1 200 OK
{"ready":true,"in_flight_requests":1}
```

### Exercise 5.2: Graceful shutdown

Trình tự thực tế (uvicorn 0.30 + `lifespan`):

```text
SIGTERM → uvicorn: ngừng nhận kết nối mới ("Shutting down")
        → chờ request đang xử lý trả lời xong
        → chạy phần sau `yield` trong lifespan (_is_ready = False, chờ _in_flight_requests về 0, đóng kết nối)
        → thoát với exit code 0
        → cuối cùng mới phát lại SIGTERM cho handler `handle_sigterm` của app (chỉ để log)
```

Test: gửi 5 request song song, 50 ms sau gửi `kill -TERM`:

```text
request 1 -> HTTP 000 (3.052565s)
request 2 -> HTTP 200 (3.054684s)
request 3 -> HTTP 000 (3.048526s)
request 4 -> HTTP 000 (3.048003s)
request 5 -> HTTP 000 (3.050764s)
process exit code = 0, thời gian từ SIGTERM tới khi thoát = 3.31 s

INFO:     Shutting down
INFO:     127.0.0.1:50974 - "POST /ask?question=Long%20task%202 HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 08:38:17,282 INFO 🔄 Graceful shutdown initiated...
2026-11-26 08:38:17,282 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [3650]
2026-11-26 08:38:17,283 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

Request đang được xử lý (request 2) hoàn thành với 200 và process thoát với exit code 0, nhưng **4 request còn lại bị cắt** (`000` = không nhận được response).

**Nguyên nhân:** endpoint khai báo `async def ask_agent` nhưng gọi `ask()`, hàm này dùng `time.sleep()` (blocking). Hàm `async` chạy thẳng trên event loop, nên trong lúc `time.sleep` thì **cả event loop đứng yên**: các request khác đã kết nối TCP nhưng chưa được đọc. Khi SIGTERM tới, uvicorn coi các kết nối chưa gửi xong request là "rảnh" và đóng chúng.

**Kiểm chứng:** chạy cùng bài test trên một bản sao trong `/tmp`, chỉ đổi `async def ask_agent` → `def ask_agent` (FastAPI chạy hàm `def` trong threadpool, không chặn event loop). Lặp 4 lần mỗi bản:

```text
=== async def + time.sleep (bản gốc): 3/5 request trả 200, exit code 0     (4 lần chạy: 1/5, 3/5, 3/5, 3/5)
=== def (chạy trong threadpool):       5/5 request trả 200, exit code 0     (4/4 lần)
```

**Bài học:** graceful shutdown không chỉ là bắt SIGTERM. Nếu code chặn event loop thì server không thể "hoàn thành request đang chạy" một cách đúng nghĩa. Với code gọi hàm blocking (mock LLM, SDK đồng bộ, Redis client đồng bộ) thì khai báo endpoint bằng `def`.

### Exercise 5.3: Stateless design (`05-scaling-reliability/production/app.py`)

**Vì sao state trong RAM hỏng khi chạy nhiều instance:** mỗi instance là một process riêng với bộ nhớ riêng. Nếu lịch sử chat lưu trong dict `conversation_history = {}`, câu 1 của user rơi vào instance A thì chỉ A nhớ; câu 2 được Nginx gửi sang B thì B không biết gì về câu 1. Ngoài ra restart hoặc redeploy là mất sạch, và scale down (tắt bớt instance) cũng làm mất dữ liệu của user đang ở instance đó.

**Cách bản production làm stateless:**

| Trước (stateful) | Sau (stateless) |
|---|---|
| `conversation_history[user_id].append(...)` trong RAM | `save_session()` / `load_session()` ghi/đọc key `session:<id>` trong Redis (dòng 59–73) |
| Instance nào lưu thì instance đó mới đọc được | Instance nào cũng đọc được vì cùng trỏ tới `REDIS_URL=redis://redis:6379/0` |
| Dữ liệu sống theo process | Dữ liệu có TTL 1 giờ (`setex(..., 3600, ...)`), Redis tự dọn session cũ |
| Client phải "dính" vào một instance (sticky session) | Client chỉ cần gửi kèm `session_id`, Nginx chia round-robin thoải mái |

Instance giờ có thể bị tắt, thay thế, nhân bản bất cứ lúc nào mà không mất dữ liệu: đây là điều kiện để scale ngang (horizontal scaling) và rolling deploy.

**Những chỗ bản mẫu vẫn chưa thật sự stateless/đúng:**
1. **Fallback âm thầm về RAM** (dòng 35–45): nếu lúc import Redis chưa sẵn sàng, `USE_REDIS = False` vĩnh viễn và instance đó âm thầm dùng dict trong RAM, gây đúng lỗi mà bài muốn tránh. Ở stack này không xảy ra nhờ `depends_on: condition: service_healthy`, nhưng trên cloud thì có thể. Nên để app khởi động bình thường, `/ready` trả 503 khi chưa kết nối được Redis, và không bao giờ fallback sang RAM.
2. **`append_to_history` không atomic**: đọc cả session → sửa → ghi đè. Hai request cùng session đến 2 instance cùng lúc thì một message bị mất. Dùng list của Redis (`RPUSH` + `LTRIM`) thì atomic.
3. **Field `turn` bị lệch 1**: `turn` được tính sau khi đã thêm câu hỏi hiện tại vào history rồi lại `+ 1`, nên request thứ 2 báo `turn 3` (thấy trong output bên dưới).

### Exercise 5.4: Load balancing

Chạy: `docker compose -p k5-day14-scaling up -d --build --scale agent=3` trong `05-scaling-reliability/production/` (Nginx mở cổng **8080**, endpoint `POST /chat`).

```text
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up 7 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-2   Up 7 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-3   Up 7 seconds (healthy)    8000/tcp
k5-day14-scaling-nginx-1   Up 7 seconds              0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up 18 seconds (healthy)   6379/tcp
```

10 request qua Nginx:

```text
request  1: served_by=instance-a1134b storage=redis
request  2: served_by=instance-9b31a2 storage=redis
request  3: served_by=instance-f40448 storage=redis
request  4: served_by=instance-a1134b storage=redis
request  5: served_by=instance-9b31a2 storage=redis
request  6: served_by=instance-f40448 storage=redis
request  7: served_by=instance-a1134b storage=redis
request  8: served_by=instance-9b31a2 storage=redis
request  9: served_by=instance-f40448 storage=redis
request 10: served_by=instance-a1134b storage=redis

# Đếm dòng "POST /chat" theo container trong `docker compose logs agent`:
      3 agent-1
      4 agent-2
      3 agent-3
```

Nginx chia **round-robin** đều theo vòng A → B → C → A... Cơ chế: trong network của Compose, tên `agent` phân giải ra IP của **cả 3** container; `upstream agent_cluster { server agent:8000; }` nhận cả 3 địa chỉ và luân phiên giữa chúng. Agent không publish port nào; chỉ Nginx mở cổng ra ngoài.

### Exercise 5.5: Test stateless

`python test_stateless.py`: gửi 5 câu trong cùng một session rồi đọc lại history.

```text
Session ID: 1c99ce2f-09d6-45b0-99fa-4a01100e27bc

Request 1: [instance-9b31a2]   Q: What is Docker?
Request 2: [instance-f40448]   Q: Why do we need containers?
Request 3: [instance-a1134b]   Q: What is Kubernetes?
Request 4: [instance-9b31a2]   Q: How does load balancing work?
Request 5: [instance-f40448]   Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-f40448', 'instance-9b31a2', 'instance-a1134b'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  ... (đủ 5 cặp user/assistant theo đúng thứ tự)
✅ Session history preserved across all instances via Redis!
```

**Giải thích:** 5 câu của cùng một cuộc hội thoại được 3 instance khác nhau trả lời, nhưng history vẫn đủ 10 message (5 hỏi + 5 đáp) theo đúng thứ tự, vì không instance nào giữ history trong RAM: mỗi request đọc session từ Redis, thêm message, ghi lại.

**Thử thêm: tắt hẳn 1 instance giữa cuộc hội thoại.** `test_stateless.py` không tự tắt instance nào, nên tôi làm thêm bước này:

```text
session = e1063911-6193-42ef-875a-36c3e671ecd7
(Turn 1, Turn 2 đã gửi)
turn 3: served_by=instance-f40448
turn 4: served_by=instance-a1134b

$ docker stop k5-day14-scaling-agent-1            # = instance-9b31a2
docker stop mất 0.46 s, exit code của container bị tắt: 0

NAME                       STATUS
k5-day14-scaling-agent-2   Up 11 seconds (healthy)
k5-day14-scaling-agent-3   Up 10 seconds (healthy)

turn 5: served_by=instance-f40448
turn 6: served_by=instance-f40448
turn 7: served_by=instance-a1134b
turn 8: served_by=instance-f40448

--- history của session sau khi 1 instance chết:
count = 14
   user : Turn 1: Hello
   user : Turn 2
   ...
   user : Turn 7
TTL của session trong Redis: 3600 s
```

Kết quả:
- **Không request nào lỗi** sau khi `agent-1` bị tắt. Nginx thử gửi vào IP đã chết, nhận lỗi kết nối và tự chuyển sang instance khác (`proxy_next_upstream error timeout http_503`). Đó là lý do `turn 5` và `turn 6` cùng do `f40448` trả lời.
- **History còn đủ 7 câu hỏi (14 message)**, kể cả các câu do instance đã chết xử lý.
- `docker stop` tắt container trong 0.46 s với exit code 0, tức tắt êm (uvicorn nhận SIGTERM vì CMD dạng exec form).

## Part 6: Final Project — `06-lab-complete/`

### Output `check_production_ready.py` (chạy đầy đủ, có Docker, trong WSL2 Ubuntu)

```text
$ cd 06-lab-complete && python check_production_ready.py
...
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Sau khi deploy, chạy lại với `--public-url https://day14-agent-h0yj.onrender.com`: thêm check `✅ Public URL: GET https://day14-agent-h0yj.onrender.com/health → 200`, kết quả `12/12 tiêu chí đạt · 44/44 checks passed`, `PASS 12/12`.

Một số dòng chi tiết đáng chú ý trong output:

```text
✅ Docker: image < 500 MB — 273 MB
✅ Khi chạy: Redis mất kết nối → /ready 503 (còn /health vẫn 200)
✅ Khi chạy: vượt giới hạn → 429 — 429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)
✅ Khi chạy: state nằm trong Redis — restart agent vẫn bị 429
✅ Khi chạy: mọi dòng log của app là JSON hợp lệ — 17 dòng JSON
✅ Khi chạy: SIGTERM lúc đang có request → request vẫn 200, process tự thoát — exit code 0
✅ Docker: `docker stop` tắt êm (exit code 0, < 10s) — exit code 0, 0.8s
```

Tiến trình: bản khung `0/12` → sau khi viết code trong `app/` (chạy `--skip-docker`) `6/12`, toàn bộ test runtime của tiêu chí 4–11 đạt → sau khi viết Dockerfile, compose, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml` `12/12`.

### Thiết kế từng phần

| Tiêu chí | File | Cách làm và lý do |
|---|---|---|
| 9. Config | `app/config.py` | Dataclass đọc mọi giá trị qua `os.getenv` (PORT, ENVIRONMENT, AGENT_API_KEY, REDIS_URL, RATE_LIMIT_PER_MINUTE, DAILY/MONTHLY_BUDGET_USD, LOG_LEVEL). `AGENT_API_KEY` **không có giá trị mặc định** (khác bản mẫu Part 4): thiếu thì mọi `/ask` bị 401 (fail closed); `ENVIRONMENT=production` mà thiếu key thì app từ chối khởi động (fail fast) |
| 5. Readiness | `app/redis_client.py` | `redis.from_url()` chỉ tạo connection pool, **chưa kết nối**, nên app khởi động được khi Redis chưa có (bài học "fallback âm thầm" ở Part 5). `redis_healthy()` gọi `PING`, mọi `RedisError` → `False`. Timeout kết nối 1 s |
| 6. API key | `app/auth.py` | `APIKeyHeader(auto_error=False)` rồi tự raise **401** cho cả thiếu lẫn sai key (bản mẫu Part 4 trả 403 khi sai). So sánh bằng `hmac.compare_digest` (thời gian hằng) |
| 7. Rate limit | `app/rate_limiter.py` | Sliding window 60 s bằng **sorted set trong Redis**, mỗi API key một key (`ratelimit:<sha256 của key>`, không lưu key thô). Trong một `MULTI/EXEC`: `ZREMRANGEBYSCORE` → `ZADD` → `ZCARD` → `EXPIRE`. **Ghi trước, đếm sau** để 2 worker không cùng lọt suất cuối (cùng ý tưởng cost guard Part 4); request bị chặn được `ZREM` để không chiếm suất. Trả 429 kèm `Retry-After` |
| 8. Cost guard | `app/cost_guard.py` | Hai bộ đếm toàn hệ thống trong Redis: `cost:daily:<YYYY-MM-DD>` và `cost:monthly:<YYYY-MM>` (tên key theo ngày/tháng nên tự reset). `check_budget()` trước khi gọi LLM: đã tiêu ≥ ngân sách → **402**. `record_cost()` sau khi gọi: `INCRBYFLOAT` (atomic) theo giá gpt-4o-mini, token ước lượng ~4 ký tự/token |
| 4. Health | `app/main.py` | `/health` **không** chạm Redis: luôn 200 khi process sống. Redis chết mà `/health` báo lỗi thì platform restart agent vô ích |
| 10. Log JSON | `app/main.py` | `JsonFormatter` dựng **dict** rồi `json.dumps` cả dict (không ghép chuỗi như bản mẫu Part 2). Logger riêng tên `agent` với handler riêng, `propagate=False` (tránh lỗi `basicConfig` ở Part 1). Middleware ghi mỗi request 1 dòng: method, path, status, ms. Không log nội dung câu hỏi hay API key |
| 11. Graceful shutdown | `app/main.py`, `Dockerfile` | Dùng `lifespan` + cơ chế sẵn có của uvicorn, **không** tự đăng ký `signal.signal(SIGTERM)` (Part 1/5: uvicorn đã ngừng nhận kết nối, chờ request đang chạy rồi mới chạy phần shutdown của lifespan). `/ask` khai báo **`def`** chứ không phải `async def` (Part 5: `async` + hàm blocking làm cắt request). Trong Docker: `CMD ["sh","-c","exec uvicorn ..."]` → uvicorn là PID 1, nhận SIGTERM trực tiếp |
| Xử lý lỗi | `app/main.py` | Handler riêng cho `RequestValidationError` (422, chỉ báo field + lý do), `RedisError` (503 + `Retry-After`, **không** bỏ qua rate limit/cost guard khi Redis lỗi), `Exception` (500 `Internal server error`, traceback chỉ nằm trong log) |
| 1. Docker | `Dockerfile` | Stage `builder` tạo venv `/opt/venv` và cài thư viện; stage `runtime` (`python:3.11-slim`) chỉ copy venv + `app/` + `utils/`, user `app` (uid 10001), `HEALTHCHECK` bằng Python (image slim không có curl), CMD nghe theo `${PORT:-8000}` với 2 worker. Image **273 MB** (theo script, MiB) |
| 2. Compose | `docker-compose.yml` | `agent` build từ Dockerfile, `env_file: .env` (`required: false`), `REDIS_URL=redis://redis:6379/0`, `depends_on: redis: condition: service_healthy`. `redis:7-alpine` có healthcheck `redis-cli ping`, `appendonly yes` + volume, không publish port 6379 ra host |
| 3. `.dockerignore` | `.dockerignore` | Loại `.env`, `.env.*` (giữ `.env.example`), `__pycache__/`, `*.pyc`, `venv/`, `.venv/`, `.git/`, tài liệu, script chấm, `benchmark-observability/` |
| 12. Deploy | `railway.toml`, `render.yaml` | Railway: `builder = "DOCKERFILE"`, `healthcheckPath = "/health"`, không có `startCommand` (dùng CMD của Dockerfile). Render: web service `runtime: docker`, `healthCheckPath: /health`, `AGENT_API_KEY` dùng `generateValue: true`, Redis là service `keyvalue` nối qua `fromService` |

### Tự kiểm tra thêm bằng `docker compose up` (ngoài script chấm)

`.env` tạm với key ngẫu nhiên (đã xoá sau khi test), `RATE_LIMIT_PER_MINUTE=10`:

```text
GET /health                        {"status":"ok","version":"1.0.0","environment":"development","uptime_seconds":0.5}  → HTTP 200
GET /ready                         {"ready":true}  → HTTP 200
POST /ask không key                {"detail":"Missing or invalid API key. Send header: X-API-Key: <key>"}  → HTTP 401
POST /ask sai key                  {"detail":"Missing or invalid API key. Send header: X-API-Key: <key>"}  → HTTP 401
POST /ask đúng key                 {"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được.","usage":{"input_tokens":4,"output_tokens":19,"cost_usd":1.2e-05}}  → HTTP 200

# Input sai — mã lỗi rõ ràng, không có stack trace:
question rỗng                      {"error":"Invalid request body","details":[{"field":"question","msg":"String should have at least 1 character"}]}  → HTTP 422
thiếu field question               {"error":"Invalid request body","details":[{"field":"question","msg":"Field required"}]}  → HTTP 422
JSON hỏng                          {"error":"Invalid request body","details":[{"field":"body","msg":"JSON decode error"}]}  → HTTP 422
question > 2000 ký tự              {"error":"Invalid request body","details":[{"field":"question","msg":"String should have at most 2000 characters"}]}  → HTTP 422
GET /ask (sai method)              {"detail":"Method Not Allowed"}  → HTTP 405

# Rate limit 10/phút (đã dùng 1 request ở trên) — gửi thêm 12 request:
200 200 200 200 200 200 200 200 200 429 429 429
HTTP/1.1 429 Too Many Requests
retry-after: 59
x-ratelimit-limit: 10
x-ratelimit-remaining: 0

# Key trong Redis:
cost:daily:2026-11-26
cost:monthly:2026-11
ratelimit:d96d7828eccf318b

# Tắt Redis (docker compose stop redis):
GET /health (Redis chết)           {"status":"ok",...}  → HTTP 200
GET /ready  (Redis chết)           {"ready":false,"reason":"redis unavailable"}  → HTTP 503
POST /ask  (Redis chết)            {"error":"Service temporarily unavailable"}  → HTTP 503
GET /ready  (Redis sống lại)       {"ready":true}  → HTTP 200
```

Log của agent, mỗi dòng 1 JSON:

```text
{"ts": "2026-11-26T09:10:52.422+00:00", "lvl": "INFO", "logger": "agent", "event": "request", "method": "POST", "path": "/ask", "status": 429, "ms": 1.6}
{"ts": "2026-11-26T09:10:56.986+00:00", "lvl": "INFO", "logger": "agent", "event": "request", "method": "GET", "path": "/ready", "status": 503, "ms": 4003.2}
{"ts": "2026-11-26T09:11:00.998+00:00", "lvl": "ERROR", "logger": "agent", "event": "redis_error", "path": "/ask", "error": "ConnectionError"}
{"ts": "2026-11-26T09:11:01.364+00:00", "lvl": "INFO", "logger": "agent", "event": "request", "method": "GET", "path": "/ready", "status": 200, "ms": 3.3}
```

**Ghi chú:**
- `/ready` mất ~4 s khi Redis chết trong Compose. Đo riêng trong container: `getaddrinfo('redis')` mất **4023 ms** rồi báo lỗi, vì container Redis dừng thì Docker xoá tên `redis` khỏi DNS nội bộ. `socket_connect_timeout=1` không bao gồm bước tra DNS. Trên cloud, tên host Redis vẫn phân giải được khi Redis lỗi, nên timeout 1 s có hiệu lực.
- Cost guard trong script chấm báo "402 ở request thứ 1" vì bộ đếm chi phí là **toàn hệ thống** và dùng chung Redis với các lần chạy trước trong cùng phiên chấm (đã có chi phí > 0.000001 USD), nên request đầu tiên đã vượt ngân sách.
- Image `docker images` báo 286 MB, script báo 273 MB: cùng một kích thước, khác đơn vị (MB = 10⁶ byte, script chia cho 1024²).

---

## AI log

Tôi làm bài cùng Claude Code, dùng như một người hướng dẫn: AI viết code, chạy và giải thích từng phần trước khi sang phần tiếp theo.

Mọi con số và output trong bài đều lấy từ lệnh chạy thật, không có số nào do AI tự đặt ra. Tôi đã đọc lại code và câu trả lời để hiểu, chạy lại chương trình để kiểm tra lại.
