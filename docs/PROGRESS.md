# Bàn giao tiến độ (cập nhật 2026-12-17)

## Trạng thái
CP1-CP7 đã commit. `make verify` đạt, `make test` 10/10 ba lần, CP6 đạt (evidence/).

## Còn lại
1. `.llm.env` vẫn ghi `gemini-3.5-flash` (đang treo). Đổi `LLM_MODEL=gemini/gemini-3.5-flash-lite` rồi `make up`.
2. Ảnh Grafana và trace Langfuse đã có trong evidence/ (ảnh Grafana mới thấy 6/16 panel).
3. Thử `make up` từ máy trống (xoá volume).
4. Nộp link repo (chú ý nhánh: main chưa có code cho đến khi merge).
5. Ổ C còn khoảng 3,8 GB khi chạy đủ 22 container.

## Lệnh thường dùng (Git Bash)
```bash
DC="docker compose -f compose/docker-compose.yml --env-file .env --env-file .llm.env --profile core --profile data --profile agents"
$DC up -d
make verify      # CP1-CP4
make test        # 10 case
```

## Quy ước và bẫy đã gặp
- Commit **chỉ đứng tên người dùng**, không thêm Co-Authored-By.
- Không in hay commit `.env`, `.llm.env`.
- Git Bash đổi đường dẫn `/...` khi gọi docker hoặc python: đặt `export MSYS_NO_PATHCONV=1`.
- Đặt `PYTHONIOENCODING=utf-8`; gửi tiếng Việt bằng Python, không dùng `curl -d`.

## Khác đặc tả (ghi vào báo cáo)
- SeaweedFS thay MinIO (image MinIO không kéo được), service vẫn tên `minio`.
- Text Embeddings Inference thay vLLM (nhẹ hơn), alias `embed`, 384 chiều.
- MCP server và research-agent dùng chung một image; agent-api và sandbox-runner dùng chung một image.
- Windows không có gVisor: sandbox dùng runc + cờ cứng hóa; sandbox-runner mount docker.sock (rủi ro).
- `/tools/call` từ chối `create_credit_request` để mọi thao tác ghi phải qua người duyệt.
- `confirmed_total_vnd` chỉ tính đơn `confirmed`.
- Với câu "Ai được phê duyệt hạn mức?", DOC-CREDIT-03 không nằm trong top 5 của embedding.
