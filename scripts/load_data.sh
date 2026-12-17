#!/usr/bin/env bash
# Sinh dữ liệu (seed cố định) và nạp vào Postgres. Idempotent: bỏ qua nếu đã có dữ liệu (dùng RESET=1 để nạp lại).
set -euo pipefail
cd "$(dirname "$0")/.."
SEED=${SEED:-28}
python scripts/gen_data.py --seed "$SEED" --out data
PSQL="docker exec -i vin-day28-postgres-1 psql -v ON_ERROR_STOP=1 -U postgres -d capstone -q"
n=$($PSQL -Atc "select count(*) from crm.accounts")
if [ "$n" != 0 ] && [ "${RESET:-0}" != 1 ]; then echo "đã có $n khách hàng, bỏ qua nạp (RESET=1 để nạp lại)"; exit 0; fi
$PSQL -c "TRUNCATE erp.credit_requests, erp.orders, crm.accounts"
for t in "crm.accounts accounts" "erp.orders orders" "erp.credit_requests credit_requests"; do
  set -- $t; $PSQL -c "\copy $1 from stdin csv header" < "data/$2.csv"
done
$PSQL -Atc "select 'accounts='||(select count(*) from crm.accounts)||' orders='||(select count(*) from erp.orders)||' credit_requests='||(select count(*) from erp.credit_requests)"
