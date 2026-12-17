#!/usr/bin/env bash
# Áp dụng db/migrations/*.sql lên DB capstone (idempotent, ghi vết trong public.schema_migrations).
set -euo pipefail
cd "$(dirname "$0")/.."
PSQL="docker exec -i vin-day28-postgres-1 psql -v ON_ERROR_STOP=1 -U postgres -d capstone -q"
$PSQL -c "CREATE TABLE IF NOT EXISTS public.schema_migrations(name text PRIMARY KEY, applied_at timestamptz DEFAULT now())"
for f in db/migrations/*.sql; do
  n=$(basename "$f")
  if [ "$($PSQL -Atc "select count(*) from public.schema_migrations where name='$n'")" = 0 ]; then
    $PSQL < "$f" && $PSQL -c "insert into public.schema_migrations(name) values ('$n')" && echo "đã áp dụng: $n"
  else echo "bỏ qua (đã có): $n"; fi
done
