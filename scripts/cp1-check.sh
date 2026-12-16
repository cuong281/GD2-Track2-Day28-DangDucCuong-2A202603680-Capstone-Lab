#!/usr/bin/env bash
# Kiểm CP1 (Core). Không in bí mật. Dùng: make verify
cd "$(dirname "$0")/.."; set -a; . ./.env; set +a
L=http://127.0.0.1:28108; Q=http://127.0.0.1:28107; fail=0
ok(){ echo "PASS  $1"; }; ko(){ echo "FAIL  $1"; fail=1; }
echo "# CP1 Core - $(date -Is)"
docker exec vin-day28-postgres-1 pg_isready -U postgres >/dev/null && ok "pg_isready" || ko "pg_isready"
[ "$(docker exec vin-day28-postgres-1 psql -U postgres -d capstone -Atc "select count(*) from pg_extension where extname='vector'")" = 1 ] && ok "\\dx có vector" || ko "vector"
[ "$(docker exec vin-day28-postgres-1 psql -U postgres -Atc 'show wal_level')" = logical ] && ok "wal_level=logical" || ko "wal_level"
[ "$(curl -s -o /dev/null -w '%{http_code}' $Q/collections)" = 401 ] && ok "Qdrant thiếu api-key -> 401" || ko "Qdrant 401"
[ "$(curl -s -o /dev/null -w '%{http_code}' -H "api-key: $QDRANT_API_KEY" $Q/collections)" = 200 ] && ok "Qdrant có api-key -> 200" || ko "Qdrant 200"
n=$(docker logs vin-day28-minio-init-1 2>&1 | grep -c 'HTTP 200'); [ "$n" -ge 3 ] && ok "3 bucket S3 (lake, artifacts, langfuse)" || ko "bucket"
[ "$(curl -s -o /dev/null -w '%{http_code}' $L/health/liveliness)" = 200 ] && ok "LiteLLM /health/liveliness" || ko "liveliness"
[ "$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer sai-key' $L/v1/models)" = 401 ] && ok "LiteLLM key sai -> 401" || ko "401"
py(){ PYTHONIOENCODING=utf-8 python -c "$1"; }
export L LITELLM_MASTER_KEY
py '
import os,json,urllib.request
def post(path,body):
    rq=urllib.request.Request(os.environ["L"]+path,data=json.dumps(body,ensure_ascii=False).encode("utf-8"),
        headers={"Authorization":"Bearer "+os.environ["LITELLM_MASTER_KEY"],"Content-Type":"application/json"})
    return json.load(urllib.request.urlopen(rq,timeout=120))
try:
    c=post("/v1/chat/completions",{"model":"llm","max_tokens":300,"messages":[{"role":"user","content":"Trả lời đúng một từ tiếng Việt: xin chào"}]})["choices"][0]["message"]["content"]
    assert c.strip(); print("PASS  chat alias llm ->",repr(c.strip()[:60]))
except Exception as e: print("FAIL  chat alias llm:",str(e)[:200])
try:
    n=len(post("/v1/embeddings",{"model":"embed","input":"hạn mức tín dụng"})["data"][0]["embedding"])
    print("PASS  embed qua LiteLLM, số chiều =",n) if n==384 else print("FAIL  embed số chiều =",n)
except Exception as e: print("FAIL  embed:",str(e)[:200])
' | tee /tmp/cp1.$$; grep -q '^FAIL' /tmp/cp1.$$ && fail=1; rm -f /tmp/cp1.$$
bash scripts/litellm-keys.sh >/dev/null 2>&1; set -a; . ./.env; set +a
py '
import os,json,urllib.request,urllib.error
def call(path,key,body=None):
    rq=urllib.request.Request(os.environ["L"]+path,data=json.dumps(body,ensure_ascii=False).encode() if body else None,headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    try: return 200,json.load(urllib.request.urlopen(rq,timeout=60))
    except urllib.error.HTTPError as e: return e.code,None
mk=os.environ["LITELLM_MASTER_KEY"]; ok=True
for n,b in(("KEY_AGENT_API",1.0),("KEY_RESEARCH",0.5),("KEY_PIPELINE",0.1)):
    c,i=call("/key/info?key="+os.environ[n],mk)
    good=c==200 and i["info"]["max_budget"]==b; ok&=good; print(("PASS" if good else "FAIL"),f" virtual key {n} ngân sách {b} USD")
c,_=call("/v1/chat/completions",os.environ["KEY_PIPELINE"],{"model":"llm","max_tokens":10,"messages":[{"role":"user","content":"hi"}]})
print(("PASS" if c in(401,403) else "FAIL"),"  KEY_PIPELINE chỉ gọi được embed (chat bị chặn:",c,")")
' | tee /tmp/cp1k.$$; grep -q '^FAIL' /tmp/cp1k.$$ && fail=1; rm -f /tmp/cp1k.$$
n=$(docker exec vin-day28-postgres-1 psql -U postgres -d litellm -Atc "select count(*) from \"LiteLLM_SpendLogs\" where call_type='aembedding'"); [ "${n:-0}" -gt 0 ] && ok "embed có ghi spend ($n bản ghi)" || ko "spend embed"
m=$(curl -s -L -H "Authorization: Bearer $LITELLM_MASTER_KEY" $L/metrics/ | grep -c '^litellm_'); [ "$m" -gt 0 ] && ok "/metrics/ có $m chuỗi litellm_*" || ko "metrics"
[ $fail = 0 ] && echo "KẾT QUẢ: CP1 ĐẠT" || echo "KẾT QUẢ: CP1 CÓ LỖI"; exit $fail
