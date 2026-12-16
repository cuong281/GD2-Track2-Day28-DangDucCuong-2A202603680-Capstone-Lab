"""Các bước Bronze -> Silver -> contract -> Gold -> publish. Mọi bước idempotent."""
import glob, json, os, re, time
import duckdb, psycopg, pyarrow as pa, yaml
from confluent_kafka import Consumer, TopicPartition
from fastapi import HTTPException
from . import common as c

TOPICS = {"vin.crm.accounts": "C", "vin.erp.orders": "O", "vin.erp.credit_requests": "R"}
OPS = {"c", "u", "d", "r"}
BRONZE_SCHEMA = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("key_id", pa.string()), ("op", pa.string()),
                           ("after_json", pa.string()), ("source_ms", pa.int64()), ("ingested_ms", pa.int64())])
QUAR_SCHEMA = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("reason", pa.string()), ("raw", pa.string())])
CONTRACT_DIR = os.environ.get("CONTRACT_DIR", "/config/contracts")


def processed_offsets():
    done = {}
    for p in ("bronze/cdc", "bronze/quarantine"):
        t = c.read_table(p)
        if t is None:
            continue
        con = duckdb.connect(); con.register("t", t)
        for topic, off in con.execute("SELECT topic, max(offset_id) FROM t GROUP BY topic").fetchall():
            done[topic] = max(done.get(topic, -1), off)
    return done


def bronze(run_id):
    with c.Lineage("bronze", run_id, ["kafka:vin.*"], ["bronze/cdc"]) as lg:
        c.BRONZE_HEARTBEAT.set(time.time())
        done = processed_offsets()
        cons = Consumer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP"], "group.id": "pipeline-bronze",
                         "enable.auto.commit": False, "auto.offset.reset": "earliest"})
        good, bad, now_ms = [], [], int(time.time() * 1000)
        try:
            for topic, prefix in TOPICS.items():
                lo, hi = cons.get_watermark_offsets(TopicPartition(topic, 0), timeout=10)
                start = max(done.get(topic, -1) + 1, lo)
                if start >= hi:
                    continue
                cons.assign([TopicPartition(topic, 0, start)])
                last, deadline = start - 1, time.time() + 60
                while last < hi - 1 and time.time() < deadline:
                    m = cons.poll(3.0)
                    if m is None or m.error():
                        continue
                    last = m.offset()
                    try:
                        key = json.loads(m.key())["id"]
                    except Exception:
                        bad.append((topic, last, "key không đọc được", (m.key() or b"").decode("utf-8", "replace")[:500])); continue
                    if m.value() is None:  # tombstone: ghi nhận để tiến offset, Silver bỏ qua
                        good.append((topic, last, key, "tombstone", None, m.timestamp()[1], now_ms)); continue
                    try:
                        v = json.loads(m.value()); op = v["op"]; src = int(v["source"]["ts_ms"])
                        assert op in OPS and re.fullmatch(rf"{prefix}-[0-9]+", key)
                        assert op == "d" or v.get("after")
                    except Exception:
                        bad.append((topic, last, "envelope sai (thiếu khóa/op/after hoặc id sai dạng)", m.value().decode("utf-8", "replace")[:500]))
                        c.CONTRACT_FAIL.labels("envelope").inc(); continue
                    good.append((topic, last, key, op, json.dumps(v["after"], ensure_ascii=False) if v.get("after") else None, src, now_ms))
        finally:
            cons.close()
        if good:
            c.append("bronze/cdc", pa.Table.from_pylist([dict(zip(BRONZE_SCHEMA.names, r)) for r in good], schema=BRONZE_SCHEMA))
        if bad:
            c.append("bronze/quarantine", pa.Table.from_pylist([dict(zip(QUAR_SCHEMA.names, r)) for r in bad], schema=QUAR_SCHEMA))
        lg.rows = len(good)
        # chưa công bố lần nào -> vẫn cho DAG đi tiếp (dựng từ máy trống / chạy lại sau sự cố)
        first = c.get_json("manifests/latest.json") is None
        return {"changed": bool(good) or first, "rows": len(good), "quarantined": len(bad)}


SILVER = {
    "accounts": ("vin.crm.accounts", ["display_name", "region", "segment", "status", ("credit_vnd", "BIGINT"), "updated_at"]),
    "orders": ("vin.erp.orders", ["account_id", ("amount_vnd", "BIGINT"), "status", "updated_at"]),
    "credit_requests": ("vin.erp.credit_requests", ["account_id", ("requested_vnd", "BIGINT"), "reason", "status", "idempotency_key", "updated_at"]),
}


def silver(run_id):
    b = c.read_table("bronze/cdc")
    if b is None:
        return {"changed": False, "rows": 0}
    changed, total = False, 0
    with c.Lineage("silver", run_id, ["bronze/cdc"], [f"silver/{n}" for n in SILVER]) as lg:
        con = duckdb.connect(); con.register("bronze", b)
        for name, (topic, cols) in SILVER.items():
            sel = ", ".join(f"CAST(json_extract_string(after_json,'$.{col[0]}') AS {col[1]}) AS {col[0]}" if isinstance(col, tuple)
                            else f"json_extract_string(after_json,'$.{col}') AS {col}" for col in cols)
            q = (f"SELECT key_id AS id, {sel} FROM (SELECT *, row_number() OVER (PARTITION BY key_id ORDER BY offset_id DESC) rn "
                 f"FROM bronze WHERE topic='{topic}') WHERE rn=1 AND op IN ('c','u','r') ORDER BY id")
            t = c.arrow(con.execute(q))
            total += t.num_rows
            changed |= c.write_if_changed(f"silver/{name}", t)
        lg.rows = total
    return {"changed": changed, "rows": total}


def _register_silver(con, names):
    for n in names:
        t = c.read_table(f"silver/{n}")
        if t is None:
            raise HTTPException(409, f"Chưa có silver/{n}")
        con.register(n, t)


def run_contract(run_id, files, tables, job):
    with c.Lineage(job, run_id, [f"silver/{n}" for n in tables], ["contracts/reports"]) as lg:
        con = duckdb.connect(); _register_silver(con, tables)
        results, failed = [], []
        for f in files:
            spec = yaml.safe_load(open(os.path.join(CONTRACT_DIR, f), encoding="utf-8"))
            for ds in spec["datasets"]:
                for chk in ds["checks"]:
                    if "min_rows" in chk:
                        n = max(0, chk["min_rows"] - con.execute(f"SELECT count(*) FROM {ds['name']}").fetchone()[0]); sample = []
                    else:
                        n = con.execute(f"SELECT count(*) FROM {ds['name']} WHERE {chk['where']}").fetchone()[0]
                        sample = con.execute(f"SELECT * FROM {ds['name']} WHERE {chk['where']} LIMIT 5").fetchall() if n else []
                    r = {"dataset": ds["name"], "check": chk["name"], "violations": n}
                    results.append(r)
                    if n:
                        failed.append({**r, "sample": [list(map(str, row)) for row in sample]})
        ts = int(time.time() * 1000)
        report = {"job": job, "airflow_run_id": run_id, "time": c.now_iso(), "checks": len(results), "failed": len(failed), "results": results}
        c.put_json(f"contracts/reports/{ts}-{job}.json", report)
        lg.rows = len(results)
        if failed:
            c.put_json(f"quarantine/contract/{ts}-{job}.json", {"time": c.now_iso(), "failed": failed})
            c.CONTRACT_FAIL.labels("contract").inc(len(failed))
            raise HTTPException(422, {"message": "Vi phạm hợp đồng dữ liệu: Gold không được công bố", "failed": [{k: f[k] for k in ("dataset", "check", "violations")} for f in failed],
                                      "quarantine": f"quarantine/contract/{ts}-{job}.json"})
        return {"ok": True, "checks": len(results)}


def contract(run_id):
    return run_contract(run_id, ["silver-core.yaml"], ["accounts", "orders", "credit_requests"], "contract")


FACTS_SQL = """
SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.status, a.credit_vnd,
       CAST(COALESCE(o.n,0) AS INTEGER) AS confirmed_orders, CAST(COALESCE(o.total,0) AS BIGINT) AS confirmed_total_vnd,
       CAST(COALESCE(r.n,0) AS INTEGER) AS open_requests
FROM accounts a
LEFT JOIN (SELECT account_id, count(*) n, sum(amount_vnd) total FROM orders WHERE status='confirmed' GROUP BY 1) o ON o.account_id=a.id
LEFT JOIN (SELECT account_id, count(*) n FROM credit_requests WHERE status='submitted' GROUP BY 1) r ON r.account_id=a.id
ORDER BY a.id"""
REGION_SQL = """
SELECT region, CAST(count(*) AS INTEGER) AS accounts, CAST(sum(credit_vnd) AS BIGINT) AS total_credit_vnd,
       CAST(sum(confirmed_orders) AS BIGINT) AS confirmed_orders, CAST(sum(confirmed_total_vnd) AS BIGINT) AS confirmed_total_vnd,
       CAST(sum(open_requests) AS BIGINT) AS open_requests
FROM account_facts GROUP BY region ORDER BY region"""


def gold(run_id):
    with c.Lineage("gold", run_id, ["silver/accounts", "silver/orders", "silver/credit_requests"], ["gold/account_facts", "gold/region_summary"]) as lg:
        con = duckdb.connect(); _register_silver(con, ["accounts", "orders", "credit_requests"])
        facts = c.arrow(con.execute(FACTS_SQL)); con.register("account_facts", facts)
        region = c.arrow(con.execute(REGION_SQL))
        ch = c.write_if_changed("gold/account_facts", facts) | c.write_if_changed("gold/region_summary", region)
        lg.rows = facts.num_rows
        return {"changed": ch, "rows": facts.num_rows, "gold_version": c.table_version("gold/account_facts")}


def publish(run_id):
    with c.Lineage("publish", run_id, ["gold/account_facts"], ["postgres:serving.account_features", "manifests/latest.json"]) as lg:
        v = c.table_version("gold/account_facts")
        if v is None:
            raise HTTPException(409, "Chưa có Gold")
        t = c.read_table("gold/account_facts", v)
        rows = [(r["account_id"], r["credit_vnd"], r["confirmed_orders"], r["confirmed_total_vnd"], r["open_requests"], v) for r in t.to_pylist()]
        dsn = f"host=postgres dbname=capstone user=ingest password={os.environ['INGEST_DB_PASSWORD']}"
        with psycopg.connect(dsn) as conn:
            with conn.transaction():  # một transaction: người đọc không bao giờ thấy trạng thái nửa vời
                cur = conn.cursor()
                cur.execute("DELETE FROM serving.account_features")
                cur.executemany("INSERT INTO serving.account_features(account_id,credit_vnd,confirmed_orders,confirmed_total_vnd,open_requests,gold_version) "
                                "VALUES (%s,%s,%s,%s,%s,%s)", rows)
        b = c.read_table("bronze/cdc"); delay = None
        if b is not None and b.num_rows:
            con = duckdb.connect(); con.register("b", b)
            d = con.execute("SELECT (ingested_ms - source_ms)/1000.0 FROM b ORDER BY ingested_ms DESC, source_ms DESC LIMIT 1").fetchone()
            delay = round(d[0], 3)
        c.put_json("manifests/latest.json", {"gold_version": v, "published_at": c.now_iso(), "rows": len(rows), "cdc_delay_seconds": delay})
        c.GOLD_VERSION.set(v); c._last_publish["t"] = time.time()
        if delay is not None:
            c.CDC_DELAY.set(delay)
        lg.rows = len(rows)
        return {"changed": True, "gold_version": v, "rows": len(rows)}
