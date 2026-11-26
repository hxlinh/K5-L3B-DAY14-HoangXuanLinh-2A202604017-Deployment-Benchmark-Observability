# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ file JSON trong [`reports/`](reports/), CSV trong [`benchmark-results/`](benchmark-results/) và ảnh trong [`screenshots/`](screenshots/).

**Họ tên:** Hoàng Xuân Lĩnh
**Ngày chạy:** 26-11-2026
**Môi trường:** Laptop Windows 11 + WSL2 Ubuntu (WSL thấy 12 CPU, 3.5 GiB RAM), Docker Desktop 29.9 (WSL2 backend), Python 3.12.16. Agent và công cụ đo chạy **trên cùng một máy**.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < **500** ms | Ở tải bình thường p95 đo được ~220 ms (mock LLM 120–180 ms + retrieval ~20 ms), nên 500 ms chừa ~2× khoảng dư. Một request "chậm bất thường" của mock (+1.5 s) chắc chắn vượt ngưỡng, nên chỉ cần > 5% request bị chậm là SLO báo vi phạm. Alert của Prometheus đặt lỏng hơn (p95 > 1 s trong 2 phút) để không báo động vì vài giây nhiễu |
| Error rate `/ask` | < **2** % | LLM upstream của mock lỗi ngẫu nhiên ~1% (`MOCK_ERROR_RATE=0.01`), nên 2% cho phép nhiễu bình thường nhưng bắt được khi lỗi tăng gấp đôi. Alert đặt ở 5% trong 1 phút. Lưu ý: với mẫu 300 request, error rate dao động mạnh (đo được 0–2.33% dù cấu hình không đổi), nên SLO thật phải đánh giá trên cửa sổ dài (vd 30 ngày) |
| Accuracy trên golden dataset | ≥ **85** % (và không regression) | Ngưỡng trong job CI [`.github/workflows/eval.yml`](.github/workflows/eval.yml). Không đặt 100% cho CI vì dataset sẽ thêm câu khó theo thời gian; thay vào đó chặn **regression**: câu đã đúng ở baseline mà giờ sai thì fail, dù accuracy vẫn ≥ 85% |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

Agent v2, cấu hình mặc định (`MOCK_SLOW_RATE=0.03`, `MOCK_ERROR_RATE=0.01`), mỗi mức 300 request.

### 2.1 Concurrency vs latency (agent v2)

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.68 | 189.6 | 219.9 | 1687.5 | 0.67% (2×503) | ✅ p95 · ✅ error |
| 10 | 41.13 | 188.7 | 219.2 | 1679.6 | 0.67% (2×503) | ✅ p95 · ✅ error |
| 50 | 115.1 | 198.5 | 274.0 | 1720.3 | 2.33% (7×503) | ✅ p95 · ❌ error |
| 100 | 65.0 | 320.7 | 2876.6 | 3123.3 | 0.00% | ❌ p95 · ✅ error |

Nguồn: `reports/load_v2_c1.json`, `load_v2_c10.json`, `load_v2_c50.json`, `load_v2_c100.json`.

**Nhận xét:** RPS **tăng gần tuyến tính tới c=10** rồi chậm lại và **giảm ở c=100**.

- Với vòng lặp đóng (mỗi "user" gửi request mới ngay khi nhận response), theo định luật Little: RPS ≈ concurrency / latency trung bình. c=1: 1 / 0.2144 s = 4.66 (đo 4.68 ✓); c=10: 10 / 0.2188 s = 45.7 (đo 41.13, chênh do overhead). Mock LLM là `async` nên agent xử lý song song được, latency gần như không đổi khi tăng concurrency → RPS tăng theo concurrency.
- **c=50** đạt 115 RPS thay vì ~200 theo lý thuyết, vì bài test chỉ có 300 request (mỗi worker 6 request, chạy 2.61 s): vài request "chậm" (1.7 s) rơi vào cuối bài là chiếm phần lớn thời gian chạy. Error rate 2.33% (7 lỗi 503) vượt SLO nhưng là nhiễu ngẫu nhiên của mock (cấu hình 1%): cùng cấu hình, các lần chạy khác ra 0–1%.
- **c=100: nút thắt nằm ở công cụ đo, không phải ở agent.** Tôi chạy lại c=100 hai lần và so latency phía client với histogram `http_request_duration_seconds` của chính agent (`/metrics`):

  | Lần chạy (c=100, ghi ra `/tmp`, không ghi đè report) | RPS | p50 / p90 client | Agent xử lý ≤ 0.3 s (phía server) | CPU agent | CPU `load_test.py` |
  |---|---|---|---|---|---|
  | 1 | 68.92 | 301.7 / 2017.4 ms | 96.0% | 37% | ~82% |
  | 2 | 58.28 | 366.2 / 2621.2 ms | 96.7% | 32% | ~79% |

  Agent vẫn xử lý 96% request dưới 0.3 s (3–4% còn lại là request "chậm" cố ý của mock) và chỉ dùng ~35% CPU. Trong khi đó `load_test.py` (1 process Python giữ 100 kết nối) gần chạm 100% của 1 core, nên request **xếp hàng ngay trong client** trước khi được gửi. Muốn đo agent ở c ≥ 100 cần công cụ đo phân tán (Locust nhiều worker, k6) hoặc chạy client trên máy khác.

### 2.2 Tail latency

Agent v2, concurrency 20, 300 request, khởi động lại agent với từng giá trị.

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 189.7 | 217.5 | 224.4 |
| 0.03 (mặc định) | 234.2 | 219.0 | 1697.1 |
| 0.1 | 321.4 | 1699.8 | 1717.4 |

Nguồn: `reports/load_v2_slow_0.json`, `load_v2_slow_0.03.json`, `load_v2_slow_0.1.json`.

**Nhận xét:**

- **p99 nhạy nhất.** Từ 0 → 0.03 (3% request chậm thêm 1.5 s): avg chỉ tăng 44.5 ms (+23%), p95 gần như không đổi (217.5 → 219.0, vì 3% < 5%), nhưng **p99 tăng 7.6 lần** (224.4 → 1697.1 ms). Lên 0.1 thì 10% > 5% nên **p95 cũng nhảy** lên 1699.8 ms.
- Percentile "nhìn thấy" request chậm ngay khi tỉ lệ chậm vượt phần đuôi nó đo (p99 → >1%, p95 → >5%); còn average bị pha loãng bởi hàng trăm request nhanh.
- **Không đặt SLO theo average:** ở 0.1, avg = 321 ms vẫn dưới 500 ms, trông "đạt", trong khi cứ 10 người dùng thì 1 người chờ > 1.7 s. SLO đặt theo p95/p99 mô tả trải nghiệm của nhóm người dùng tệ nhất, đúng thứ cần bảo vệ.
- Phụ: RPS giảm 103.42 → 64.9 → 50.18 khi tăng slow rate, vì mỗi request chậm giữ một trong 20 "suất" concurrency lâu hơn (định luật Little).

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100.0% (23/23) |
| Avg tokens / câu | 57.3 | 109.0 | 116.3 |
| Tổng cost (USD) | 0.000406 | 0.000760 | 0.000813 |
| Cost / câu đúng (USD) | 0.00040635 | 0.00003619 | 0.00003537 |
| Latency p50 / p95 (ms) | 160.6 / 179.7 | 188.1 / 207.7 | 196.5 / 224.0 |
| Quality gate | **FAIL** (≥ 80%) | **PASS** (≥ 80%, 0 regression so với v1) | **PASS** (≥ 100%, 0 regression so với v2) |

Nguồn: `reports/eval_v1.json`, `reports/eval_v2.json` (`--baseline reports/eval_v1.json`), `reports/eval_v2_fixed.json` (`--min-accuracy 1.0 --baseline reports/eval_v2.json`).

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `security-02` ("JWT khác gì API key trong xác thực?") | `token`, `hết hạn`, `chữ ký` | KB không có tài liệu nào khớp nên v2 trả câu chung chung. Thêm vào `KNOWLEDGE_BASE` tài liệu kích hoạt bởi `["jwt", "api key"]`, nội dung so sánh API key (chuỗi bí mật cố định) với JWT (token có chữ ký số, chứa thời điểm hết hạn) |
| `scaling-03` ("Kubernetes HPA scale dựa trên những chỉ số nào?") | `cpu`, `memory`, `custom metrics` | Thêm tài liệu kích hoạt bởi `["hpa", "kubernetes", "autoscal"]`, nội dung: HPA scale số pod theo CPU, memory hoặc custom metrics |

Kiểm tra không regression **trước** khi chạy eval: so tài liệu mà `retrieve_context()` chọn cho cả 23 câu giữa KB cũ (bản trong git) và KB mới, thì chỉ đúng 2 câu trên đổi tài liệu (`security-02`, `scaling-03`), 21 câu còn lại giữ nguyên. Eval sau đó xác nhận `Câu bị regression: 0`. Không sửa `golden_dataset.jsonl`. Phần sửa đã chép sang `production/utils/mock_llm.py` để stack Docker cũng đạt 100%.

**Quality gate trong CI:** [`.github/workflows/eval.yml`](.github/workflows/eval.yml) chạy ở mỗi Pull Request: bật agent v2 (`MOCK_ERROR_RATE=0` để gate đo chất lượng chứ không fail vì lỗi ngẫu nhiên), chạy `run_eval.py --min-accuracy 0.85 --baseline reports/eval_v2_fixed.json`. `run_eval.py` thoát với **exit code 1** khi accuracy < ngưỡng hoặc có câu bị regression, nên step fail, job fail và PR bị đánh dấu ❌. Bật branch protection "Require status checks to pass" cho `main` thì PR không merge được. Đã thử: chạy gate 85% với agent v1 → `Quality gate ... ❌ FAIL`, `exit code = 1`; v2 sau khi sửa → `✅ PASS`, `exit code = 0`.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chi phí mỗi câu tăng gần gấp đôi**: v2 tốn 109.0 token/câu so với 57.3 (+90%) vì tài liệu retrieve được nhét vào prompt, nên tổng cost tăng từ $0.000406 lên $0.000760 (+87%).
- **Latency tăng nhẹ**: p95 +28 ms (179.7 → 207.7), do bước retrieval (~20 ms) và prompt dài hơn (mock cộng 0.2 ms/token input).
- **Nhưng cost cho mỗi câu ĐÚNG giảm 11 lần** ($0.00040635 → $0.00003619), vì v1 gần như chỉ trả lời đúng 1 câu: tiền bỏ ra cho v1 phần lớn là trả cho câu sai. Đây là lý do "cost / câu đúng" là chỉ số so sánh tốt hơn "cost / câu": nó gộp cả chất lượng lẫn chi phí. Sau khi sửa KB, cost / câu đúng còn giảm tiếp ($0.00003537) dù tổng cost tăng nhẹ.
- Kết luận: v2 đáng đánh đổi. Muốn giảm token có thể chỉ lấy đoạn liên quan nhất của tài liệu (chunk nhỏ hơn) thay vì cả tài liệu.

---

## 4. Observability stack (production)

Stack chạy bằng `docker compose -p k5-day14-observability up -d --build` trong `06-lab-complete/benchmark-observability/production/` (2 agent, Nginx, Prometheus, Grafana, Jaeger, Locust).

> **Sửa lỗi Dockerfile của stack:** lần đầu bật stack, agent crash liên tục (`Restarting`), log `ModuleNotFoundError: No module named 'uvicorn'`, mọi request qua Nginx trả 502. Nguyên nhân: builder cài package bằng `pip install --user` rồi copy sang `/home/agent/.local`, nhưng user `agent` được tạo với home `/app` (`useradd -d /app`), nên Python tìm package ở `/app/.local`. Sửa bằng 1 dòng `ENV PYTHONUSERBASE=/home/agent/.local` trong `production/Dockerfile` (giống Dockerfile ở `05-scaling-reliability`). File CSV của lần chạy lỗi đã bị ghi đè bằng lần chạy lại sau khi sửa.

### 4.0 Exercise 7.4: đọc dashboard khi có tải (Locust 30 users, 2 instance)

Số liệu lấy bằng PromQL trên Prometheus (cửa sổ 1 phút, lúc 10:37:46 UTC), khớp với ảnh [`grafana-dashboard.png`](screenshots/grafana-dashboard.png) (panel Latency p95 = 295.58 ms, Traffic 18.9 req/s, Error rate 0.48%):

1. **p95 = 294.9 ms, avg = 235.4 ms** (p99 = 1841.7 ms). Khoảng cách p95 − avg chỉ ~60 ms, nghĩa là 95% request có latency khá đồng đều (đều do LLM mock 120–180 ms quyết định). Nhưng **p99 gấp ~8 lần avg**: phần đuôi ~3% request "chậm bất thường" (+1.5 s) bị avg và cả p95 che mất. Trên panel *Latency /ask — p50/p95/p99*, đường p99 nằm trên vạch đỏ 1 s trong khi p50/p95/avg sát đáy.
2. **Nginx chia gần như đều:** `172.19.0.4:8000` = 9.36 req/s, `172.19.0.8:8000` = 9.15 req/s (~51% / 49%), đúng kiểu round-robin.
3. **Input 1433 tokens/s > output 761 tokens/s** (trung bình mỗi call: 78.6 input / 41.8 output). Input của LLM = system prompt + **tài liệu retrieve được (RAG)** + câu hỏi, còn output chỉ là câu trả lời ngắn. RAG làm input dài thêm đáng kể. Tuy vậy giá output đắt gấp 4 lần input ($0.0006 so với $0.00015 / 1K token), nên chi phí vẫn chủ yếu đến từ output.
4. **`curl http://localhost:8080/metrics` → `404 Not Found`**, vì `nginx.conf` có `location = /metrics { return 404; }`. Metrics không public ra Internet vì lộ thông tin nội bộ (tên route, lưu lượng, version, model, chi phí), giúp kẻ tấn công dò hệ thống. Prometheus vẫn scrape được vì nó gọi **thẳng** từng agent `:8000` trong mạng nội bộ Docker (`dns_sd_configs`), không đi qua Nginx.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals): [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png)
- [x] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian): [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png)
- [x] Một trace lỗi trong Jaeger (có event `exception`): [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png)
- [x] Trang Alerts của Prometheus với ít nhất 2 alert đang **firing**: [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png) (`AgentHighErrorRate` = 0.2127 và `LLMCostBurnRateHigh` = 8.53 $/giờ cùng FIRING, trong thí nghiệm A + C)

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` (bật **cùng lúc** với C) | `AgentHighErrorRate` | pending sau **30 s**, **firing sau 89 s** (= ~30 s để error rate cửa sổ 1 phút vượt 5% + `for: 1m`) | Golden Signals → **Error rate** chuyển đỏ (~20.8%; alert ghi 0.2127); trong Jaeger xuất hiện nhiều trace lỗi có event `exception` |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` | pending sau **23 s**, **firing sau 146 s** (= ~23 s để p95 cửa sổ 1 phút vượt 1 s + `for: 2m`) | ⏱️ **Latency /ask p50/p95/p99**: p95 = **1917 ms**, p99 = 1983 ms, trong khi avg chỉ 646 ms và p50 = 212 ms. Đúng kiểu tail latency: 30% request chậm làm p95 nhảy vọt, avg tăng ít hơn nhiều |
| C | `LLM_MODEL=mock-llm-large` (bật cùng lúc với A) | `LLMCostBurnRateHigh` | pending sau **25 s**, **firing sau 143 s** (= ~25 s để cost/giờ vượt $2 + `for: 2m`) | Hàng 🤖 LLM → **Cost USD/giờ** tăng vọt ($1.98 → $7.13 sau 2.4 phút, alert ghi $8.53 và còn tăng vì cửa sổ 5 phút); p95 `/ask` 294 → 631 ms do model lớn chậm hơn 2.5 lần |
| D | `docker pause k5-day14-observability-agent-1` | `AgentInstanceDown` | pending sau **11 s**, **firing sau 41 s** (scrape mỗi 5 s thất bại → `up == 0` + `for: 30s`) | 🚦 **Instances up** 2 → 1 (`up{instance="172.19.0.2:8000"} = 0`). Nhưng panel **Error rate** của agent vẫn xanh (0.31%), trong khi log Nginx ~60 s sau khi pause có **14 × 504**, 2 × 503, 350 × 200 |
| E | `AGENT_VERSION=v1` | **Không có alert nào firing** trong 4 phút quan sát | — | 🤖 **Retrieval hit ratio** mất dữ liệu (v1 không retrieve); input tokens/request giảm từ ~78 xuống ~36 (263.8 tokens/s ÷ 7.42 req/s); bảng version: `agent_info{version="v1"}`; câu trả lời thành câu chung chung *"Đây là câu trả lời từ AI agent (mock)..."*. Latency, error, cost đều bình thường |

Cách chạy: Locust headless chạy nền (A + C: 15 user; B, D, E: 12 user), đổi cấu hình bằng biến môi trường khi `docker compose -p k5-day14-observability up -d --scale agent=2 agent` (không tạo file `.env`). Một script poll `GET /api/v1/alerts` của Prometheus mỗi 5 giây và ghi lại lúc mỗi alert chuyển `pending`/`firing`, tính từ lúc chạy lệnh đổi cấu hình. Trả lại cấu hình mặc định và chờ tới khi không còn alert nào active trước mỗi thí nghiệm. Ảnh [`prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png) chụp lúc A + C cùng firing.

**Quan sát thêm:**

- **Alert chi phí đặt ngưỡng sai so với tải thật.** Với 30 user và cấu hình mặc định (chưa phá gì), cost = **$2.42/giờ** > ngưỡng $2/giờ nên `LLMCostBurnRateHigh` **firing sẵn**. Một alert kêu suốt ở trạng thái bình thường làm đội vận hành quen dần và bỏ qua (alert fatigue). Vì vậy tôi giảm tải xuống 15 user (baseline $1.98/giờ, vẫn sát ngưỡng) cho thí nghiệm C. Ngưỡng nên đặt theo **ngân sách** (vd budget tháng ÷ 720 giờ, cộng hệ số an toàn), hoặc dùng burn rate theo % ngân sách giống error budget, thay vì một con số cố định không gắn với lưu lượng. `alert_rules_test.yml` cũng **không có test** nào cho alert này (`promtool test rules` → `SUCCESS` với 3 test case: error 10% → firing, error 1% → không firing, instance mất → firing).
- **Mỗi lần tạo lại container, `AgentInstanceDown` chuyển `pending` vài giây** (A + C: +3 s; B: +8 s; E: +7 s) rồi tự hết, nhờ `for: 30s` nên không thành firing. Đây là IP container cũ còn trong DNS service discovery một chu kỳ `refresh_interval`. Ví dụ cụ thể vì sao alert cần `for`.
- **D: vì sao 504 không hiện trên dashboard:** request bị Nginx gửi vào instance đang pause thì không ai trả lời; kết nối TCP vẫn được kernel nhận (socket còn listen), nên Nginx chờ hết `proxy_read_timeout 10s` rồi trả **504**. Request đó chưa bao giờ được agent xử lý xong, nên metric của agent không đếm. `POST` không phải request idempotent nên Nginx cũng không tự thử lại sang instance khác khi timeout. Muốn thấy lỗi này cần giám sát ở tầng load balancer (metric/log của Nginx) hoặc synthetic check từ bên ngoài.
- **E: `AgentHighLatencyP95` chuyển `pending` ở +224 s rồi chưa kịp firing khi hết 4 phút** (p95 = 1514 ms lúc đó). Không do v1 (v1 không retrieve, prompt ngắn hơn nên còn nhanh hơn), mà vì ở tải thấp (~7 req/s), 3% request chậm cố ý của mock nằm sát ngưỡng 5% của p95, nên p95 dao động ngẫu nhiên qua lại quanh 1 s. Đây đúng là lý do cần `for: 2m`.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Đổi về v1 là lỗi **chất lượng**: agent vẫn nhanh, không lỗi, rẻ hơn, nên mọi metric hạ tầng (4 Golden Signals) đều "xanh". Observability hạ tầng chỉ trả lời "agent có *chạy* không", không trả lời "agent có *đúng* không". Cách phát hiện:

1. **Chặn trước khi deploy:** quality gate trong CI ([`.github/workflows/eval.yml`](.github/workflows/eval.yml)) chạy eval trên golden dataset. Ở Part 7 Bước 1, v1 chỉ đạt 4.3% → `exit code 1` → PR không merge được. Đây là lớp bảo vệ chính.
2. **Metric hành vi của agent, có alert:** retrieval hit ratio (v2 luôn ≈ 100%, v1 thì mất dữ liệu), số token input / request (giảm ~một nửa), tỉ lệ câu trả lời "chung chung/không biết". Một alert như "retrieval hit ratio < 80% trong 10 phút" hoặc "`agent_info` có version lạ" sẽ bắt được thí nghiệm E.
3. **Eval online trên traffic thật:** lấy mẫu vài % request production, chấm bằng LLM-as-judge hoặc so với đáp án đã biết, vẽ thành metric accuracy theo thời gian và alert khi giảm.
4. **Tín hiệu từ người dùng:** nút 👍/👎, tỉ lệ hỏi lại cùng một câu, tỉ lệ chuyển sang hỗ trợ viên.
5. **Canary deploy:** cho phiên bản mới nhận một phần nhỏ traffic, so các metric chất lượng ở trên với bản cũ trước khi chuyển hết.

### 4.3 Debug bằng trace

Trace chậm nhất trong 30 phút (tìm qua Jaeger API v3, lọc `duration ≥ 1s`, sắp xếp giảm dần), ảnh [`jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png):

- `trace_id`: `8688de4e96119eccf87fdc63a8743b92`
- Tổng thời gian: **2832.7 ms**
- Span chiếm nhiều thời gian nhất: **`chat mock-llm-small`, 2807.0 ms (99.1%)**. Các span còn lại: `agent.run` 2823.6 ms (span cha bao ngoài), `agent.retrieve_context` 15.9 ms (0.6%). `gen_ai.usage.input_tokens = 80`, `output_tokens = 43`.
- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep 8688de4e96119eccf87fdc63a8743b92`):

```json
{"ts": "2026-11-26T10:38:08.524506+00:00", "level": "INFO", "service": "observable-agent", "instance": "0db1756f7a88", "event": "llm_call", "trace_id": "8688de4e96119eccf87fdc63a8743b92", "span_id": "3300666d311ca2c3", "request_id": "fed133339963", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 80, "output_tokens": 43, "cost_usd": 3.8e-05, "llm_ms": 1638.6}
{"ts": "2026-11-26T10:38:08.528360+00:00", "level": "INFO", "service": "observable-agent", "instance": "0db1756f7a88", "event": "http_request", "trace_id": "8688de4e96119eccf87fdc63a8743b92", "span_id": "3300666d311ca2c3", "request_id": "fed133339963", "method": "POST", "route": "/ask", "status": 200, "ms": 2829.9}
```

**Kết luận từ trace:** chậm nằm ở **lời gọi LLM**, không phải code của agent (retrieval chỉ 15.9 ms). Đây là một request rơi vào nhóm "chậm bất thường" của mock: log ghi `llm_ms = 1638.6`, tức latency mock định ra là 120–180 ms + 1500 ms.

**Chi tiết đáng chú ý:** span LLM đo được **2807 ms**, lớn hơn `llm_ms = 1638.6` (thời gian mock *định* chờ) khoảng **1.17 s**. Mock chờ bằng `await asyncio.sleep(...)`, nên phần dư là thời gian event loop **thức dậy muộn**. Nguyên nhân khả dĩ nhất: container agent bị giới hạn `cpus: "0.5"` và bị cgroup **throttle**. Đọc `/sys/fs/cgroup/cpu.stat` trong 2 container sau các bài tải: `nr_throttled` = 345/4566 và 330/4726 chu kỳ (~7%), tổng `throttled_usec` ≈ 26.3 s và 23.5 s. Trace này bắt đầu lúc 10:38:05 UTC, ngay sau khi tạo lại container và tăng tải. Bài học: muốn biết request chậm vì upstream hay vì chính service thiếu CPU, cần so **thời gian upstream thật sự** (`llm_ms` trong log) với **thời gian span**, cộng thêm metric CPU throttling của container.

**Trace lỗi**, ảnh [`jaeger-error-trace.png`](screenshots/jaeger-error-trace.png): `trace_id = f004872eaf187e1b1633d98d6cdc28b5`, 92.8 ms, HTTP 503. Span `chat mock-llm-small` (73.1 ms) và `agent.run` có status lỗi và event `exception`: `utils.mock_llm.LLMError: Upstream LLM error: 503 Service Unavailable (mock)`. Log tương ứng:

```json
{"ts": "2026-11-26T10:38:39.846982+00:00", "level": "INFO", "service": "observable-agent", "instance": "8f5e264dea3c", "event": "llm_error", "trace_id": "f004872eaf187e1b1633d98d6cdc28b5", "span_id": "2228d4e31986232a", "request_id": "8d8f37cb1aea", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
{"ts": "2026-11-26T10:38:39.847264+00:00", "level": "INFO", "service": "observable-agent", "instance": "8f5e264dea3c", "event": "http_request", "trace_id": "f004872eaf187e1b1633d98d6cdc28b5", "span_id": "2228d4e31986232a", "request_id": "8d8f37cb1aea", "method": "POST", "route": "/ask", "status": 503, "ms": 92.3}
```

Request lỗi nhanh hơn request thành công (92.8 ms so với ~190 ms) vì mock mô phỏng "lỗi đến sớm" (chờ một nửa latency rồi raise).

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 59.86 | 190 | 250 | 1700 | 76 / 7094 (1.07%) |
| 3 | 60.43 | 190 | 260 | 1700 | 70 / 7164 (0.98%) |

Số liệu của dòng `POST /ask` trong `benchmark-results/scale_1_stats.csv` và `scale_3_stats.csv` (Locust `-u 100 -r 10 -t 2m`). Dòng Aggregated (gồm cả `/health`): 65.86 và 66.29 req/s. Mọi failure đều là `503` (lỗi upstream giả lập ~1% của mock), không có lỗi do quá tải (`scale_*_failures.csv`). Trước mỗi lần chạy đã kiểm tra Prometheus thấy đúng 1 rồi 3 target `up`.

**Giải thích kết quả:** scale 1 → 3 instance **không cải thiện** gì: RPS, p50, p95, p99 gần như giữ nguyên (p95 250 → 260 ms nằm trong sai số). Có 2 lý do:

1. **Throughput bị giới hạn bởi mô hình tải, không phải bởi server.** Mỗi user Locust nghỉ 0.5–2 s (trung bình 1.25 s) giữa các request, nên 100 user chỉ tạo tối đa ≈ 100 / (1.25 s + ~0.24 s latency) ≈ **67 req/s**, đúng bằng mức đo được (65.86 và 66.29). Một instance đã phục vụ hết lượng này mà latency vẫn như lúc tải nhẹ (p50 = 190 ms, giống lúc đo với 1 user ở develop), tức là chưa bão hoà. Thêm instance không tạo thêm request.
2. **Nút thắt latency nằm ở LLM (upstream), không ở agent.** Gần như toàn bộ thời gian một request là chờ LLM (trace: span LLM chiếm 99%). p99 = 1700 ms chính là 3% request "chậm" của mock (+1.5 s). Scale agent không làm LLM nhanh hơn. Thêm instance chỉ có ích khi agent tự nó là nút thắt (CPU hết, hàng đợi dài). Muốn giảm latency của agent gọi LLM phải tác động vào LLM: cache câu trả lời, streaming, model nhỏ/nhanh hơn, timeout + retry/hedging cho phần đuôi, hoặc tăng quota/rate limit phía nhà cung cấp.

Muốn thấy scale có tác dụng, phải tạo tải vượt sức 1 instance: tăng số user hoặc giảm `wait_time`, rồi xem panel "Requests/s theo instance" và CPU throttling.

---

## 6. Kết luận

- 3 điều tôi học được về benchmark & observability:
  1. **Trung bình nói dối, percentile thì không.** Với 10% request chậm, avg = 321 ms trông vẫn đạt SLO 500 ms, nhưng p95 = 1700 ms (mục 2.2); ở thí nghiệm B, p95 = 1917 ms trong khi avg = 646 ms. SLO và alert phải đặt theo p95/p99.
  2. **Phải kiểm tra chính công cụ đo và chỗ nút thắt trước khi kết luận.** Ở c = 100, `load_test.py` (1 process Python, ~80% CPU) mới là thứ nghẽn, agent vẫn xử lý 96% request < 0.3 s; scale 1 → 3 instance không đổi gì vì tải bị giới hạn bởi think time của Locust và latency nằm ở LLM. Đối chiếu số phía client với histogram phía server, và thời gian span với `llm_ms` trong log, mới chỉ ra đúng chỗ.
  3. **Metric hạ tầng không thấy lỗi chất lượng, và metric của service không thấy lỗi ở tầng trên nó.** Đổi về v1 (accuracy 91% → 4%) không làm alert nào kêu; 504 của Nginx khi một instance treo không hiện trên dashboard của agent. Cần thêm eval (CI + online), metric hành vi của agent, và giám sát ở load balancer. Alert cũng là code: phải có test và ngưỡng hợp lý, nếu không sẽ kêu sai như `LLMCostBurnRateHigh` ở tải bình thường.
- Nếu đưa agent này lên production thật, tôi sẽ thêm:
  - **Metric / alert chất lượng:** retrieval hit ratio thấp (vd < 80% trong 10 phút), accuracy của eval online, tỉ lệ 👎 của người dùng, version lạ xuất hiện trong `agent_info`.
  - **Chi phí theo ngân sách:** đổi `LLMCostBurnRateHigh` sang burn rate theo % ngân sách ngày/tháng (cảnh báo nhanh khi đốt nhanh, cảnh báo chậm khi đốt đều), cộng chi phí theo từng API key/khách hàng (giữ cardinality thấp: chỉ theo nhóm khách hàng).
  - **Giám sát tầng ngoài:** metric 5xx/504 và upstream latency của Nginx/load balancer, synthetic check gọi `/ask` từ bên ngoài mỗi phút; alert error budget burn rate (nhiều cửa sổ 5 phút / 1 giờ) thay vì ngưỡng tức thời.
  - **Saturation:** CPU throttling của container (`container_cpu_cfs_throttled_periods_total`) và độ trễ event loop, vì trace chậm ở mục 4.3 cho thấy giới hạn 0.5 CPU có thể làm request chậm thêm ~1.2 s.
  - **LLM upstream:** tỉ lệ lỗi/429 theo provider và model, p99 latency LLM riêng, kèm timeout + retry có giới hạn.

---

## Phụ lục A — Exercise 7.1: đọc `/metrics` của agent develop

Output thật của `curl -s http://localhost:8002/metrics | grep -v "^#"` sau 2 request `/ask`:

**1. Ví dụ mỗi loại metric**

| Loại | Ví dụ trong output | Đặc điểm |
|---|---|---|
| **Counter** | `http_requests_total{method="POST",route="/ask",status="200"} 2.0`, `llm_tokens_total{model="mock-llm-small",type="input"} 163.0`, `llm_cost_usd_total{model="mock-llm-small"} 8.145e-05` | Chỉ tăng (reset về 0 khi process restart). Dùng `rate()` để ra "bao nhiêu mỗi giây" |
| **Gauge** | `agent_in_flight_requests 0.0`, `agent_info{model="mock-llm-small",version="v2"} 1.0` | Lên xuống tuỳ ý: giá trị **hiện tại** (số request đang xử lý). `agent_info` là mẹo gắn thông tin phiên bản vào label, giá trị luôn = 1 |
| **Histogram** | `http_request_duration_seconds_bucket{le="0.2",method="POST",route="/ask"} 1.0` … `{le="0.3",...} 2.0`, kèm `_count 2.0` và `_sum 0.3999` | Đếm số quan sát rơi vào từng bucket **cộng dồn** (`le` = ≤). Prometheus dùng `histogram_quantile()` trên các bucket để ước lượng p95/p99 |

**2. Nếu dùng URL thật (`request.url.path`) làm label `route`:** mỗi URL khác nhau tạo một time series mới cho **mọi** metric có label `route` (counter + ~13 series bucket của histogram). Bot quét gọi hàng nghìn URL lạ (`/wp-admin`, `/.env`, `/a1b2c3`...) sẽ tạo hàng chục nghìn series chỉ dùng một lần. Prometheus giữ mỗi series trong RAM và index, nên RAM tăng không giới hạn, query chậm, có thể bị OOM, và kẻ tấn công **cố ý** làm sập hệ thống giám sát chỉ bằng cách gọi URL ngẫu nhiên. Dùng route **template** giới hạn số giá trị bằng số route khai báo trong code. Đã thử: gọi `/wp-admin` và `/.env` (đều 404) thì cả hai gộp vào **một** series:

```text
http_requests_total{method="GET",route="unmatched",status="404"} 2.0
```

**3. Metric mới `agent_question_length_chars`** (đã thêm vào `develop/app.py`): Histogram với bucket `(20, 50, 100, 200, 500, 1000, 2000)`, bám giới hạn `max_length=2000` của request, `observe(len(body.question))` ở đầu `/ask`. Không làm label `length="..."` vì độ dài có vô số giá trị, lại thành bùng nổ cardinality. Output sau 2 câu hỏi dài 40 và 23 ký tự:

```text
agent_question_length_chars_bucket{le="20.0"} 0.0
agent_question_length_chars_bucket{le="50.0"} 2.0
...
agent_question_length_chars_count 2.0
agent_question_length_chars_sum 63.0
```
