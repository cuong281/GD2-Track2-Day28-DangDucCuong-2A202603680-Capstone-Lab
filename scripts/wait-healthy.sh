#!/usr/bin/env bash
# Chờ mọi container có healthcheck ở trạng thái healthy (bỏ qua job chạy một lần). Dùng thay cho `up --wait`.
set -uo pipefail
TIMEOUT=${1:-300}; end=$((SECONDS+TIMEOUT))
while [ $SECONDS -lt $end ]; do
  bad=$(docker ps -a --filter "label=com.docker.compose.project=vin-day28" --format '{{.Names}} {{.Status}}' \
        | grep -Ev 'Exited \(0\)' | grep -E '\((health: starting|unhealthy)\)|Restarting' || true)
  [ -z "$bad" ] && { echo "Tất cả service đã sẵn sàng."; exit 0; }
  sleep 5
done
echo "Hết thời gian chờ:"; echo "$bad"; exit 1
