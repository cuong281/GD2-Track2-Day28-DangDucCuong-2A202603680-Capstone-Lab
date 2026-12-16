#!/usr/bin/env python3
"""Kiểm CP3 (Lakehouse + Airflow) qua DAG thật. Không in bí mật. Dữ liệu được trả về giá trị ban đầu khi kết thúc."""
import base64, datetime as dt, json, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

sys.stdout.reconfigure(encoding="utf-8")
ENV = dict(l.strip().split("=", 1) for l in open(".env", encoding="utf-8") if "=" in l and not l.startswith("#"))
FAIL = []


def check(ok, msg):
    print(("PASS  " if ok else "FAIL  ") + msg, flush=True)
    if not ok:
        FAIL.append(msg)
    return ok


def http(url, headers, body=None, method=None):
    rq = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
                                headers={"Content-Type": "application/json", **headers}, method=method)
    try:
        with urllib.request.urlopen(rq, timeout=300) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except OSError as e:
        return 0, str(e)


def pipe(path, post=False):
    return http("http://127.0.0.1:28116" + path, {"Authorization": "Bearer " + ENV["PIPELINE_TOKEN"]}, {"airflow_run_id": "cp3-check"} if post else None)


def airflow(path):
    tok = base64.b64encode(f"admin:{ENV['AIRFLOW_ADMIN_PASSWORD']}".encode()).decode()
    return http("http://127.0.0.1:28102/api/v1" + path, {"Authorization": "Basic " + tok})


def docker(*args, inp=None):
    r = subprocess.run(["docker", "exec", *args], capture_output=True, text=True, encoding="utf-8", input=inp)
    if r.returncode:
        raise RuntimeError(r.stderr[:300])
    return r.stdout.strip()


def sql(q):
    return docker("vin-day28-postgres-1", "psql", "-U", "postgres", "-d", "capstone", "-Atc", q)


def wait(fn, timeout=240, step=5):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


def facts(a):
    s, b = pipe(f"/facts/{a}")
    return b if s == 200 else {"_status": s}


def version():
    s, b = pipe("/publication")
    return b["gold_version"] if s == 200 else None


def runs_since(t0):
    s, b = airflow("/dags/day28_data/dagRuns?limit=15&order_by=-start_date")
    if s != 200:
        return []
    out = []
    for r in b["dag_runs"]:
        if r["start_date"] and dt.datetime.fromisoformat(r["start_date"]) >= t0:
            s2, ti = airflow(f"/dags/day28_data/dagRuns/{urllib.parse.quote(r['dag_run_id'], safe='')}/taskInstances")
            if s2 == 200:
                out.append({t["task_id"]: t["state"] for t in ti["task_instances"]})
    return out


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


ACC = "C-1002"
print(f"# CP3 Lakehouse + Airflow - {dt.datetime.now().astimezone().isoformat(timespec='seconds')}")
s, b = airflow("/dags")
check(s == 200 and {d["dag_id"] for d in b["dags"]} >= {"day28_data", "day28_docs"}, "2 DAG đã nạp (day28_data, day28_docs)")
check(wait(lambda: version() is not None, 180), "đã có Gold công bố")
orig = int(sql(f"select credit_vnd from crm.accounts where id='{ACC}'"))
try:
    # 1. sửa nguồn -> Gold tăng version, facts đổi
    v0, t = version(), time.time()
    sql(f"update crm.accounts set credit_vnd={orig + 1_000_000}, updated_at=now() where id='{ACC}'")
    ok = wait(lambda: facts(ACC).get("credit_vnd") == orig + 1_000_000)
    check(ok and version() > v0, f"[1] sửa nguồn -> gold_version {v0} -> {version()} và /facts đổi sau {time.time() - t:.0f}s")

    # 2. vượt trần -> contract đỏ, Gold giữ nguyên
    v1, good, t0 = version(), facts(ACC)["credit_vnd"], utcnow()
    sql(f"update crm.accounts set credit_vnd=500000000, updated_at=now() where id='{ACC}'")
    bad = wait(lambda: next((r for r in runs_since(t0) if r.get("contract_check") == "failed" and r.get("silver_to_gold") == "upstream_failed"), None))
    check(bad, "[2] DAG đỏ ở contract_check, silver_to_gold = upstream_failed")
    check(version() == v1 and facts(ACC)["credit_vnd"] == good, f"[2] Gold KHÔNG đổi (version {version()}, credit_vnd {facts(ACC)['credit_vnd']})")
    q = docker("vin-day28-pipeline-1", "python", "-c", "from app import common as c; print(len(c.list_keys('quarantine/contract/')))")
    check(int(q) >= 1, f"[2] có bản ghi quarantine ({q})")
    t = utcnow()
    sql(f"update crm.accounts set credit_vnd={orig + 2_000_000}, updated_at=now() where id='{ACC}'")
    ok = wait(lambda: facts(ACC).get("credit_vnd") == orig + 2_000_000)
    green = wait(lambda: any(r.get("publish") == "success" for r in runs_since(t)), 90)
    check(ok and green and version() > v1, f"[2] sửa lại -> DAG xanh, Gold công bố version {version()}")

    # 3. thêm rồi xóa khách -> xuất hiện rồi biến mất khỏi Gold
    sql("delete from crm.accounts where id='C-9999'")
    sql("insert into crm.accounts(id,display_name,region,segment,status,credit_vnd) values ('C-9999','Công ty Kiểm Thử','Huế','sme','active',5000000)")
    check(wait(lambda: facts("C-9999").get("account_id") == "C-9999"), "[3] khách mới C-9999 xuất hiện trong Gold")
    sql("delete from crm.accounts where id='C-9999'")
    check(wait(lambda: facts("C-9999").get("_status") == 404), "[3] xóa khách -> biến mất khỏi Gold")

    # 4. replay bronze không trùng dòng
    sql(f"update crm.accounts set credit_vnd={orig}, updated_at=now() where id='{ACC}'")
    wait(lambda: facts(ACC).get("credit_vnd") == orig)
    time.sleep(15)
    pipe("/steps/bronze", post=True)
    n0 = pipe("/tables")[1]["bronze/cdc"]["rows"]
    r1, r2 = pipe("/steps/bronze", post=True)[1], pipe("/steps/bronze", post=True)[1]
    n1 = pipe("/tables")[1]["bronze/cdc"]["rows"]
    check(r1["rows"] == 0 and r2["rows"] == 0 and n0 == n1, f"[4] chạy lại bronze 2 lần: số dòng {n0} -> {n1} (không đổi)")

    # 5. tìm kiếm ngữ nghĩa (vai viewer)
    s, e = http("http://127.0.0.1:28108/v1/embeddings", {"Authorization": "Bearer " + ENV["KEY_PIPELINE"]},
                {"model": "embed", "input": "Ai được phê duyệt hạn mức tín dụng?"})
    s, r = http("http://127.0.0.1:28107/collections/docs/points/search", {"api-key": ENV["QDRANT_API_KEY"]},
                {"vector": e["data"][0]["embedding"], "limit": 5, "with_payload": ["doc_id", "category"],
                 "filter": {"must": [{"key": "min_role_rank", "range": {"lte": 0}}]}})
    hits = [(x["payload"]["doc_id"], x["payload"]["category"]) for x in r["result"]]
    check(hits and hits[0][1] == "credit", f"[5] tài liệu đứng đầu thuộc nhóm tín dụng: {[h[0] for h in hits]}")
    print("INFO  DOC-CREDIT-03 (quy trình phê duyệt) " + ("nằm trong top 5" if "DOC-CREDIT-03" in [h[0] for h in hits] else "KHÔNG nằm trong top 5"))

    s, ev = pipe("/lineage/events?limit=200")
    types = {x["eventType"] for x in ev["events"]} if s == 200 else set()
    check({"START", "COMPLETE", "FAIL"} <= types, f"lineage có đủ START/COMPLETE/FAIL ({sorted(types)})")
finally:
    sql("delete from crm.accounts where id='C-9999'")
    sql(f"update crm.accounts set credit_vnd={orig}, updated_at=now() where id='{ACC}'")
    print(f"INFO  đã trả {ACC}.credit_vnd về {orig}")

print("KẾT QUẢ: CP3 ĐẠT" if not FAIL else f"KẾT QUẢ: CP3 CÓ LỖI ({len(FAIL)})")
sys.exit(1 if FAIL else 0)
