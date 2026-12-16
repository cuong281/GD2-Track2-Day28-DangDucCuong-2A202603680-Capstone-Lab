#!/bin/sh
# Đăng ký (hoặc cập nhật) connector Debezium. Idempotent: PUT /connectors/<tên>/config.
set -eu
URL=http://connect:8083
until curl -sf "$URL/connectors" >/dev/null; do echo "chờ connect..."; sleep 3; done
curl -sf -o /dev/null -w 'PUT config -> HTTP %{http_code}\n' -X PUT "$URL/connectors/day28-postgres/config" -H 'Content-Type: application/json' -d @- <<JSON
{
  "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
  "database.hostname": "postgres", "database.port": "5432",
  "database.user": "cdc", "database.password": "${CDC_PASSWORD}", "database.dbname": "capstone",
  "topic.prefix": "vin",
  "plugin.name": "pgoutput", "slot.name": "day28_slot",
  "publication.name": "day28_publication", "publication.autocreate.mode": "disabled",
  "table.include.list": "crm.accounts,erp.orders,erp.credit_requests",
  "snapshot.mode": "initial", "tombstones.on.delete": "true",
  "key.converter": "org.apache.kafka.connect.json.JsonConverter", "key.converter.schemas.enable": "false",
  "value.converter": "org.apache.kafka.connect.json.JsonConverter", "value.converter.schemas.enable": "false"
}
JSON
for i in $(seq 1 40); do
  s=$(curl -sf "$URL/connectors/day28-postgres/status" | sed -n 's/.*"connector":{"state":"\([A-Z]*\)".*/\1/p')
  [ "$s" = RUNNING ] && { echo "connector RUNNING"; exit 0; }
  sleep 3
done
echo "connector không RUNNING"; curl -s "$URL/connectors/day28-postgres/status"; exit 1
