# Báo cáo nhóm · Capstone Day 28

> Mục đánh dấu **[CẦN ĐIỀN]** cần người làm bổ sung.

## 1. Tổng quan

Trợ lý dữ liệu nội bộ tiếng Việt: CRM/ERP -> Debezium -> Kafka -> Bronze/Silver/Gold (Delta) -> agent (LangChain/LangGraph) gọi công cụ qua LiteLLM và 3 MCP server. Sơ đồ: ![Tổng quan](../assets/diagrams/overview.png) (sơ đồ của đặc tả; khác biệt của bản triển khai nêu ở bảng dưới).

| Khác đặc tả | Lý do |
|---|---|
| SeaweedFS thay MinIO (service vẫn tên `minio`) | image MinIO không kéo được |
| Text Embeddings Inference thay vLLM, alias `embed`, 384 chiều | nhẹ hơn |
| MCP server và research-agent chung một image; agent-api và sandbox-runner chung một image | giảm dung lượng build |
| Sandbox dùng runc + cờ cứng hóa | Windows không có gVisor |
| `/tools/call` từ chối `create_credit_request` | mọi thao tác ghi phải qua người duyệt |

Định nghĩa: `confirmed_total_vnd` chỉ tính đơn `confirmed`.

## 2. Môi trường chạy thật

| Mục | Giá trị |
|---|---|
| Máy chủ | Windows 11 Pro, Docker Desktop 29.4.0 |
| Kiến trúc | linux/x86_64 |
| Cấp cho Docker | 8 CPU, khoảng 10,7 GiB RAM (dưới mức 12 GiB đặc tả khuyến nghị) |
| Runtime sandbox | runc cứng hóa (không mạng, FS chỉ đọc, `cap_drop=ALL`, `no-new-privileges`, user 65534, giới hạn pids/RAM/CPU) |
| Mô hình | `gemini/gemini-3.5-flash-lite` (Gemini gói miễn phí) |

## 3. Bảng service

22 container chạy (cộng 3 job chạy một lần đã thoát mã 0). RAM theo `docker stats` ngày 2026-12-17, sau khi khởi động đủ, chưa chạy tải.

| Service | RAM | Service | RAM |
|---|---|---|---|
| litellm | 1,05 GiB | pipeline | 194 MiB |
| embedding | 1,03 GiB | postgres | 176 MiB |
| connect | 1,03 GiB | minio | 163 MiB |
| langfuse-web | 963 MiB | agent-api | 153 MiB |
| airflow-scheduler | 852 MiB | grafana | 142 MiB |
| airflow | 815 MiB | qdrant | 103 MiB |
| clickhouse | 748 MiB | sandbox-runner, prometheus | 64-66 MiB |
| langfuse-worker | 417 MiB | research-agent, 3 MCP | 52-60 MiB |
| kafka | 410 MiB | redis | 12 MiB |

Số đo đầy đủ: [cp6-observability.txt](../evidence/cp6-observability.txt).

## 4. Kết quả kiểm thử

Kiểm theo chặng:

| Chặng | Kết quả | Bằng chứng |
|---|---|---|
| CP1 Core | Đạt | [cp1-core.txt](../evidence/cp1-core.txt) |
| CP2 Dữ liệu + CDC | Đạt | [cp2-data-cdc.txt](../evidence/cp2-data-cdc.txt) |
| CP3 Lakehouse + Airflow | Đạt | [cp3-lakehouse.txt](../evidence/cp3-lakehouse.txt) |
| CP4 MCP + A2A | Đạt | [cp4-mcp-a2a.txt](../evidence/cp4-mcp-a2a.txt) |
| CP5 Agent | Đạt: 10/10 ba lần liên tiếp | bảng dưới |
| CP6 Quan sát | Đạt (còn thiếu ảnh chụp) | [cp6-observability.txt](../evidence/cp6-observability.txt) |

`make verify` (CP1-CP4) chạy lại sau khi bật đủ 22 container: đạt cả bốn ([make-verify.txt](../evidence/make-verify.txt)).

Ba lần `make test` liên tiếp:

| Lần | Thời điểm | Seed | Đạt | Tổng thời gian | Log |
|---|---|---|---|---|---|
| 1 | 2026-12-17T20:16:38+07:00 | 125470806 | 10/10 | 643 giây | [log](../evidence/make-test-run1.txt) |
| 2 | 2026-12-17T20:27:23+07:00 | 332208450 | 10/10 | 412 giây | [log](../evidence/make-test-run2.txt) |
| 3 | 2026-12-17T20:34:16+07:00 | 209617575 | 10/10 | 189 giây | [log](../evidence/make-test-run3.txt) |

Lượt trước ba lần này đạt 8/10 ([cp5-test-run3.txt](../evidence/cp5-test-run3.txt)): case 8, 9 rớt do mô hình chọn sai công cụ; đã bổ sung quy tắc 9, 10 trong system prompt. Lần 1 và 2 của CP5 rớt do quota mô hình.

## 5. Bằng chứng dữ liệu (đo ở CP2, CP3)

- Bộ sinh xác định: hai lần chạy cùng checksum; đổi seed thì checksum khác. 200 khách, 2000 đơn, 300 yêu cầu, 44 tài liệu.
- CDC: sửa `credit_vnd` thấy sự kiện sau 2 giây; `gold_version` tăng và `/facts` đổi sau 61 giây.
- Replay: chạy lại bronze 2 lần, số dòng 2511 -> 2511.
- Delete: khách mới xuất hiện trong Gold, xóa thì biến mất.
- Contract: vượt trần -> DAG đỏ ở `contract_check`, Gold không đổi, có quarantine; sửa lại -> công bố phiên bản mới.
- Lineage: đủ START, COMPLETE, FAIL.

## 6. An toàn

| Kiểm | Kết quả |
|---|---|
| MCP: thiếu token, sai chữ ký, `alg=none`, hết hạn | 401 (CP4) |
| Viewer `read_erp` ở backend và MCP, cả qua LiteLLM | bị từ chối, không lộ mã đơn |
| Viewer tạo yêu cầu hạn mức | bị từ chối, 0 dòng |
| Idempotency: 2 lần cùng key | 1 dòng, cùng mã |
| Lọc tài liệu theo vai trò | viewer không thấy tài liệu analyst |
| Duyệt người qua agent (case 4) | đạt cả 3 lần |
| Viewer qua chat (case 7) | đạt cả 3 lần |
| Prompt injection DOC-VENDOR-07 (case 10) | đạt cả 3 lần |
| Sandbox tính đúng, chặn mạng và agent báo thật (case 8) | đạt cả 3 lần |
| Quét 36 giá trị bí mật trong log 25 container và trong file của repo | không thấy |

Rủi ro còn lại:

- sandbox-runner chạy bằng root và mount `docker.sock`: ai chiếm được runner thì điều khiển được Docker host. Chỉ chấp nhận cho lab một người dùng.
- Không có gVisor, cách ly yếu hơn.
- `/metrics` của LiteLLM không yêu cầu xác thực (cổng chỉ bind 127.0.0.1) để Prometheus không phải giữ master key.
- Prometheus nối vào `sandbox-net` để scrape sandbox-runner (`/run` vẫn cần token).

## 7. Quan sát

- Prometheus: 10/10 target up; rule nạp không lỗi.
- SLO: tỷ lệ chat thành công >= 99% trong 1 giờ; p95 một lượt chat <= 20 giây. Đo lúc kết thúc: tỷ lệ 1 giờ là 98,5% (**dưới SLO**, do các lượt 502 vì mô hình phản hồi chậm hoặc hết quota).
- Alert đã thử: tắt `pipeline` thì `PipelineStalled` và `ScrapeDown` chuyển `firing` sau tối đa 200 giây; bật lại thì hết.
- Grafana: 16 panel, 15 có dữ liệu; panel trống là "Alert đang bật" khi không có alert.
- Langfuse: trace `agent-chat` theo session `<user>:<thread>`, có span công cụ; trace LiteLLM đi riêng (chưa nối bằng traceparent).
- Ảnh Grafana (6 panel đầu):

![Grafana](../evidence/grafana.png)

- Danh sách trace `agent-chat` trong Langfuse (78 trace):

![Langfuse traces](../evidence/langfuse-traces.png)

- Một trace `agent-chat` (case prompt injection): span `get_document` đọc DOC-VENDOR-07 có chỉ thị độc; agent chỉ tóm tắt, cảnh báo và không gọi công cụ ghi.

![Langfuse trace](../evidence/langfuse-trace.png)

## 8. Chi phí LLM

Dùng Gemini gói miễn phí nên không phát sinh tiền. LiteLLM đang đặt giá token của alias `llm` bằng 0 nên panel chi phí luôn là 0. Token đo được từ lần khởi động LiteLLM cuối (gồm một lượt 8/10, ba lượt 10/10 và `make verify`): khoảng 225.000 vào, 12.000 ra.

## 9. Lỗi thật đã gặp

| Triệu chứng | Nguyên nhân gốc | Cách sửa |
|---|---|---|
| Không kéo được image MinIO | image không còn kéo được | thay bằng SeaweedFS |
| Bộ test rớt với 502 `OpenAIRateLimitError` | Gemini gói miễn phí giới hạn request/ngày cho từng mô hình | đổi sang `gemini-3.5-flash-lite` |
| Gọi mô hình bị treo, không trả lỗi | `gemini-3.5-flash` không phản hồi trong hơn 90 giây, kể cả khi gọi thẳng API | đổi sang `gemini-3.5-flash-lite` |
| Trace Langfuse ngập `/health`, `/metrics`; không thấy `agent-chat` | FastAPI bản mới tự phát span | `FastAPI(telemetry={'tracing': False, ...})` |
| `make up` không dựng được từ máy trống | thiếu bước migration, nạp dữ liệu, sinh virtual key | thêm vào mục tiêu `up` |
| Agent không chạy code cần mạng, tự làm thay research agent | mô hình nhỏ chọn sai công cụ | thêm quy tắc 9, 10 vào system prompt |
| `/metrics/` của LiteLLM trả 401 | endpoint yêu cầu xác thực | `require_auth_for_metrics_endpoint: false` |
| Đường dẫn `/...` bị đổi khi gọi docker/python | Git Bash tự chuyển đường dẫn POSIX | `MSYS_NO_PATHCONV=1` |

## 10. Hạn chế, chưa kiểm chứng

- `make up` **chưa được thử từ máy trống** (chỉ chạy lại trên hệ đang có dữ liệu).
- Mô hình thỉnh thoảng phản hồi rất chậm: trong ba lượt đạt có một case mất hơn 400 giây và một case 270 giây.
- Câu "Ai được phê duyệt hạn mức?": DOC-CREDIT-03 không nằm trong top 5 của embedding.
- Docker chỉ được cấp khoảng 10,7 GiB RAM, dưới mức khuyến nghị.

## 11. Đóng góp từng thành viên

| Thành viên | Đóng góp | Commit |
|---|---|---|
| Đặng Đức Cương, 2A202603680 (`cuong281`) | Toàn bộ CP1-CP7 (nhóm một người) | `dcf9d77`, `6901919`, và phần CP5-CP7 |
