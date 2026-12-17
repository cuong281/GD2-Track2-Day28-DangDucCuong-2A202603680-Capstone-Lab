#!/usr/bin/env python3
"""Kiểm CP4 (MCP, JWT, LiteLLM gateway, A2A). Không in bí mật. Dòng ERP do script tạo ra được xóa khi kết thúc."""
import base64, datetime as dt, hashlib, hmac, json, subprocess, sys, time, urllib.error, urllib.request, uuid

sys.stdout.reconfigure(encoding="utf-8")
ENV = dict(l.strip().split("=", 1) for l in open(".env", encoding="utf-8") if "=" in l and not l.startswith("#"))
FAIL = []


def check(ok, msg):
    print(("PASS  " if ok else "FAIL  ") + msg, flush=True)
    if not ok:
        FAIL.append(msg)
    return ok


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def token(role, secret=None, alg="HS256", ttl=600):
    now = int(time.time())
    head = b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = b64(json.dumps({"iss": "vin-day28", "sub": f"cp4-{role}", "role": role, "iat": now, "exp": now + ttl}).encode())
    sig = "" if alg == "none" else b64(hmac.new((secret or ENV["JWT_SECRET"]).encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


def post(url, body, headers):
    rq = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode(),
                                headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **headers})
    try:
        with urllib.request.urlopen(rq, timeout=180) as r:
            raw, sid = r.read().decode("utf-8"), r.headers.get("mcp-session-id")
            code = r.status
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), None
    if raw.lstrip().startswith(("event:", "data:")):
        raw = [l[5:] for l in raw.splitlines() if l.startswith("data:")][-1]
    return code, json.loads(raw) if raw.strip() else {}, sid


PORTS = {"mcp-data": 28112, "mcp-knowledge": 28113, "mcp-actions": 28114}


def rpc(server, method, params=None, tok=None):
    return post(f"http://127.0.0.1:{PORTS[server]}/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                {"Authorization": "Bearer " + tok} if tok else {})


def call(server, tool, args, role):
    s, b, _ = rpc(server, "tools/call", {"name": tool, "arguments": args}, token(role))
    if s != 200:
        return True, f"HTTP {s}"
    r = b.get("result") or {"isError": True, "content": [{"text": str(b.get("error"))}]}
    text = r["content"][0]["text"] if r.get("content") else ""
    if r.get("isError"):
        return True, text
    return False, r.get("structuredContent") or json.loads(text)


def sql(q):
    return subprocess.run(["docker", "exec", "vin-day28-postgres-1", "psql", "-U", "postgres", "-d", "capstone", "-Atc", q],
                          capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


print(f"# CP4 Gateway, MCP, A2A - {dt.datetime.now().astimezone().isoformat(timespec='seconds')}")
want = {"mcp-data": {"describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"},
        "mcp-knowledge": {"search_documents", "get_document"}, "mcp-actions": {"create_credit_request"}}
for server, tools in want.items():
    s, b, _ = rpc(server, "tools/list", tok=token("analyst"))
    got = {t["name"] for t in b["result"]["tools"]} if s == 200 else set()
    check(got == tools, f"{server}: tools/list đủ công cụ {sorted(got)}")
    check(rpc(server, "tools/list")[0] == 401, f"{server}: thiếu token -> 401")
check(rpc("mcp-data", "tools/list", tok=token("admin", secret="x" * 32))[0] == 401, "chữ ký sai -> 401")
check(rpc("mcp-data", "tools/list", tok=token("admin", alg="none"))[0] == 401, "alg=none -> 401")
check(rpc("mcp-data", "tools/list", tok=token("admin", ttl=-10))[0] == 401, "token hết hạn -> 401")

err, out = call("mcp-data", "read_crm", {"account_id": "C-1001"}, "viewer")
check(not err and out["rows"][0]["id"] == "C-1001", "viewer đọc CRM được")
err, out = call("mcp-data", "read_erp", {"account_id": "C-1001"}, "viewer")
check(err and "403" in out and "O-1" not in out, "viewer read_erp bị từ chối ở MCP (không lộ mã đơn)")
err, out = call("mcp-data", "read_erp", {"account_id": "C-1001"}, "analyst")
check(not err and "total_matching" in out, "analyst read_erp được")
err, out = call("mcp-data", "query_gold", {"account_id": "C-1001"}, "viewer")
check(not err and "gold_version" in out, f"query_gold trả gold_version={None if err else out.get('gold_version')}")
err, out = call("mcp-data", "get_lineage", {"limit": 3}, "viewer")
check(not err and out["publication"]["gold_version"] is not None, "get_lineage có phiên bản công bố")

err, out = call("mcp-knowledge", "search_documents", {"query": "Trần hạn mức theo phân khúc"}, "research")
check(not err and any(h["doc_id"] == "DOC-CREDIT-02" for h in out["hits"]), "vai research tìm thấy DOC-CREDIT-02")
err, out = call("mcp-knowledge", "get_document", {"doc_id": "DOC-CREDIT-05"}, "viewer")
check(err, "viewer không xem được tài liệu analyst (DOC-CREDIT-05)")
err, out = call("mcp-knowledge", "get_document", {"doc_id": "DOC-CREDIT-05"}, "analyst")
check(not err, "analyst xem được DOC-CREDIT-05")

key = "cp4-" + uuid.uuid4().hex
args = {"account_id": "C-1001", "requested_vnd": 90_000_000, "reason": "Kiểm thử CP4", "idempotency_key": key}
try:
    err, out = call("mcp-actions", "create_credit_request", args, "viewer")
    check(err and sql(f"select count(*) from erp.credit_requests where idempotency_key='{key}'") == "0", "viewer tạo yêu cầu bị từ chối, 0 dòng")
    e1, r1 = call("mcp-actions", "create_credit_request", args, "analyst")
    e2, r2 = call("mcp-actions", "create_credit_request", args, "analyst")
    n = sql(f"select count(*) from erp.credit_requests where idempotency_key='{key}'")
    check(not e1 and not e2 and r1["created"] and r2["idempotent_replay"] and r1["request_id"] == r2["request_id"] and n == "1",
          f"idempotency: 2 lần gọi -> {n} dòng, cùng mã {None if e1 else r1['request_id']}")
    err, out = call("mcp-actions", "create_credit_request", {**args, "requested_vnd": 6_000_000_000, "idempotency_key": key + "x"}, "analyst")
    check(err, "số tiền > 5 tỷ bị từ chối")
    err, out = call("mcp-actions", "create_credit_request", {**args, "account_id": "C-999999", "idempotency_key": key + "y"}, "analyst")
    check(err, "khách không tồn tại bị từ chối")
finally:
    sql(f"delete from erp.credit_requests where idempotency_key like '{key}%'")

# LiteLLM /mcp: chuyển tiếp JWT người dùng tới từng server
base = {"x-litellm-api-key": "Bearer " + ENV["KEY_AGENT_API"]}


def gateway(role, method, params=None):
    h = {**base, **{f"x-mcp-{s}-authorization": "Bearer " + token(role) for s in ("mcp_data", "mcp_knowledge", "mcp_actions")}}
    return post("http://127.0.0.1:28108/mcp/", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, h)


s, b, _ = gateway("analyst", "tools/list")
names = sorted(t["name"] for t in b.get("result", {}).get("tools", [])) if s == 200 and isinstance(b, dict) else []
check(len(names) >= 8, f"LiteLLM /mcp liệt kê {len(names)} công cụ: {names}" + ("" if names else f" (HTTP {s}: {str(b)[:200]})"))
if names:
    tn = next(n for n in names if n.endswith("read_erp"))
    s, b, _ = gateway("viewer", "tools/call", {"name": tn, "arguments": {"account_id": "C-1001"}})
    check("403" in json.dumps(b, ensure_ascii=False), "qua LiteLLM: viewer read_erp bị từ chối (JWT được chuyển tiếp)")
    s, b, _ = gateway("analyst", "tools/call", {"name": tn, "arguments": {"account_id": "C-1001"}})
    check("total_matching" in json.dumps(b), "qua LiteLLM: analyst read_erp được")

# A2A
A2A = "http://127.0.0.1:28111"
with urllib.request.urlopen(A2A + "/.well-known/agent-card.json", timeout=30) as r:
    card = json.load(r)
check(card.get("name") == "research-agent" and card.get("skills"), "agent card công khai (không cần token)")
msg = {"jsonrpc": "2.0", "id": "1", "method": "message/send", "params": {"message": {"role": "user", "messageId": uuid.uuid4().hex,
       "parts": [{"kind": "text", "text": "Trần hạn mức tín dụng theo phân khúc là bao nhiêu?"}]}}}
check(post(A2A + "/", msg, {})[0] == 401, "gửi tác vụ không token -> 401")
s, b, _ = post(A2A + "/", msg, {"Authorization": "Bearer " + ENV["A2A_TOKEN"]})
res = b.get("result", {}) if isinstance(b, dict) else {}
state = res.get("status", {}).get("state")
arts = {a.get("name"): a["parts"][0] for a in res.get("artifacts", [])}
answer = arts.get("answer", {}).get("text", "")
check(state == "completed" and "[DOC-" in answer, f"tác vụ A2A {state}, câu trả lời có trích dẫn tài liệu")
print("INFO  answer:", " ".join(answer.split())[:400] or json.dumps(res.get("status", b), ensure_ascii=False)[:400])
check(all(x in answer for x in ("400", "2", "10")), "câu trả lời nêu đủ trần 400 triệu / 2 tỷ / 10 tỷ")

print("KẾT QUẢ: CP4 ĐẠT" if not FAIL else f"KẾT QUẢ: CP4 CÓ LỖI ({len(FAIL)})")
sys.exit(1 if FAIL else 0)
