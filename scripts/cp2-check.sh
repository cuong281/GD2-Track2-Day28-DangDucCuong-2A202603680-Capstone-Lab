#!/usr/bin/env bash
# Kiểm CP2 (Dữ liệu + CDC). Không in bí mật.
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."; fail=0
ok(){ echo "PASS  $1"; }; ko(){ echo "FAIL  $1"; fail=1; }
K="docker exec vin-day28-kafka-1 /opt/kafka/bin"; PS="docker exec vin-day28-postgres-1 psql -U postgres -d capstone -Atc"
echo "# CP2 Dữ liệu và CDC - $(date -Is)"
T=$(mktemp -d); a=$(python scripts/gen_data.py --seed 28 --out "$T/a" | sed 's/.*checksum=//'); b=$(python scripts/gen_data.py --seed 28 --out "$T/b" | sed 's/.*checksum=//')
c=$(python scripts/gen_data.py --seed 99 --out "$T/c" | sed 's/.*checksum=//'); rm -rf "$T"
[ "$a" = "$b" ] && ok "bộ sinh xác định: 2 lần chạy cùng checksum ${a:0:16}…" || ko "checksum khác nhau"
[ "$a" != "$c" ] && ok "đổi seed -> checksum khác" || ko "đổi seed không đổi dữ liệu"
echo "$($PS "select count(*) from crm.accounts") $($PS "select count(*) from erp.orders") $($PS "select count(*) from erp.credit_requests")" | grep -q '^200 2000 300$' && ok "Postgres: 200 khách / 2000 đơn / 300 yêu cầu" || ko "số dòng nguồn"
[ "$($PS "select count(*) from crm.accounts a where credit_vnd > case segment when 'sme' then 400000000 when 'mid' then 2000000000 else 10000000000 end")" = 0 ] && ok "không khách nào vượt trần phân khúc" || ko "vượt trần"
[ "$(ls data/docs | wc -l)" -ge 40 ] && ok "$(ls data/docs | wc -l) tài liệu chính sách (có DOC-VENDOR-07: $(test -f data/docs/DOC-VENDOR-07.json && echo có || echo THIẾU))" || ko "tài liệu < 40"
[ "$(curl -s http://127.0.0.1:28115/connectors/day28-postgres/status | python -c "import sys,json;d=json.load(sys.stdin);print(d['connector']['state'],d['tasks'][0]['state'])")" = "RUNNING RUNNING" ] && ok "Debezium connector + task RUNNING" || ko "connector"
for pair in "vin.crm.accounts crm.accounts" "vin.erp.orders erp.orders" "vin.erp.credit_requests erp.credit_requests"; do set -- $pair
  n=$($K/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic $1 2>/dev/null | awk -F: '{s+=$3} END{print s}'); d=$($PS "select count(*) from $2")
  [ "$n" -ge "$d" ] && ok "topic $1: $n sự kiện >= $d dòng nguồn (snapshot đủ)" || ko "topic $1: $n < $d"; done
old=$($PS "select credit_vnd from crm.accounts where id='C-1001'"); new=$((old+1000000))
off=$($K/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic vin.crm.accounts | awk -F: '{print $3}'); s=$(date +%s)
$PS "update crm.accounts set credit_vnd=$new where id='C-1001'" >/dev/null
m=$($K/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic vin.crm.accounts --partition 0 --offset $off --max-messages 1 --timeout-ms 20000 2>/dev/null); e=$(date +%s)
$PS "update crm.accounts set credit_vnd=$old where id='C-1001'" >/dev/null
echo "$m" | grep -q "\"credit_vnd\":$new" && ok "sửa credit_vnd -> sự kiện CDC sau $((e-s)) giây" || ko "không thấy sự kiện CDC"
[ $fail = 0 ] && echo "KẾT QUẢ: CP2 ĐẠT" || echo "KẾT QUẢ: CP2 CÓ LỖI"; exit $fail
