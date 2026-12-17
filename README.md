# Trợ lý dữ liệu nội bộ · Capstone Day 28

Trợ lý tiếng Việt trả lời về khách hàng, đơn hàng, hạn mức tín dụng và chính sách nội bộ của một nhà phân phối thiết bị văn phòng; chỉ ghi yêu cầu nâng hạn mức vào ERP sau khi người có quyền duyệt. Toàn bộ chạy bằng Docker Compose.

![Tổng quan kiến trúc](assets/diagrams/overview.png)

## Yêu cầu

Docker Desktop (khuyến nghị >= 12 GiB RAM, khoảng 20 GB đĩa trống), Git Bash, `make`, `openssl`, Python 3.12 có `pyyaml`, và API key của một mô hình hỗ trợ tool calling.

## Chạy từ máy trống

```bash
git clone <link-repo> day28 && cd day28
make env        # sinh .env (bí mật ngẫu nhiên) và .llm.env rỗng
# mở .llm.env, điền LLM_API_KEY và LLM_MODEL (định dạng LiteLLM, ví dụ anthropic/claude-haiku-4-5)
make up         # tải mô hình embedding, migration, nạp dữ liệu, sinh virtual key, khởi động
make verify     # kiểm CP1-CP4
make test       # 10 case chấp nhận
```

`make status`, `make stop`. Một lượt `make test` cần nhiều hơn 20 request LLM, gói Gemini miễn phí không đủ.

## Cổng (chỉ bind 127.0.0.1)

| Cổng | Service | Đăng nhập (mật khẩu trong `.env`) |
|---|---|---|
| 28101 | agent-api | `analyst` / `ANALYST_PASSWORD`, `viewer` / `VIEWER_PASSWORD` |
| 28102 | Airflow | `admin` / `AIRFLOW_ADMIN_PASSWORD` |
| 28103 | S3 (SeaweedFS) | `S3_ACCESS_KEY` / `S3_SECRET_KEY` |
| 28105 | Grafana | `admin` / `GRAFANA_ADMIN_PASSWORD` |
| 28106 | Prometheus | |
| 28107 | Qdrant | `QDRANT_API_KEY` |
| 28108 | LiteLLM | `LITELLM_MASTER_KEY` |
| 28109 | Langfuse | `admin@example.com` / `LANGFUSE_ADMIN_PASSWORD` |
| 28111 | research-agent (A2A) | `A2A_TOKEN` |
| 28112-28114 | MCP data, knowledge, actions | JWT |
| 28115 | Kafka Connect | |
| 28116 | pipeline | `PIPELINE_TOKEN` |

## Thành viên

Xem [TEAM.md](TEAM.md). Báo cáo: [submission/REPORT.md](submission/REPORT.md). Bằng chứng: [evidence/](evidence/).

## Đặc tả

[Kiến trúc](docs/ARCHITECTURE.md) · [Service](docs/SERVICES.md) · [Dữ liệu](docs/DATA-SPEC.md) · [API](docs/API-SPEC.md) · [Chặng](guides/PHASES.md) · [Case chấp nhận](tests/ACCEPTANCE.md)
