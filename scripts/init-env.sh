#!/usr/bin/env bash
# Sinh .env (secret ngẫu nhiên) từ danh sách tên trong .env.example. Idempotent: chỉ thêm biến còn thiếu.
set -euo pipefail
cd "$(dirname "$0")/.."
touch .env; chmod 600 .env
while IFS= read -r line; do
  line="${line%$'\r'}"
  [[ "$line" =~ ^([A-Z][A-Z0-9_]*)=$ ]] || continue
  name="${BASH_REMATCH[1]}"
  [[ "$name" == LLM_* || "$name" == KEY_* ]] && continue   # LLM_* nằm trong .llm.env; KEY_* do litellm-keys.sh sinh
  case "$name" in
    LANGFUSE_ENCRYPTION_KEY) value=$(openssl rand -hex 32) ;;   # Langfuse bắt buộc 64 ký tự hex
    LANGFUSE_PUBLIC_KEY)     value="pk-lf-$(openssl rand -hex 16)" ;;
    LANGFUSE_SECRET_KEY)     value="sk-lf-$(openssl rand -hex 16)" ;;
    *)                       value=$(openssl rand -hex 16) ;;
  esac
  grep -q "^${name}=" .env || echo "${name}=${value}" >> .env
done < .env.example
grep -q '^COMPOSE_PROJECT_NAME=' .env || echo "COMPOSE_PROJECT_NAME=vin-day28" >> .env
if [ ! -f .llm.env ]; then
  printf 'LLM_API_KEY=\nLLM_MODEL=\n' > .llm.env; chmod 600 .llm.env
  echo ">> Đã tạo .llm.env rỗng: hãy điền LLM_API_KEY và LLM_MODEL."
fi
echo "OK: .env có $(grep -c '=' .env) biến."
