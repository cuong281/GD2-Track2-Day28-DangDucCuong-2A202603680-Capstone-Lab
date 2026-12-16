import hmac, os, time
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from . import common as c, docs, steps

app = FastAPI(title="pipeline")
TOKEN = os.environ["PIPELINE_TOKEN"]
STEP_FN = {"bronze": steps.bronze, "silver": steps.silver, "contract": steps.contract, "gold": steps.gold, "publish": steps.publish,
           "docs_bronze": docs.docs_bronze, "docs_silver": docs.docs_silver, "docs_contract": docs.docs_contract, "docs_embed": docs.docs_embed}
TABLES = ["bronze/cdc", "bronze/quarantine", "bronze/docs", "silver/accounts", "silver/orders", "silver/credit_requests", "silver/documents",
          "gold/account_facts", "gold/region_summary"]


def auth(authorization: str = Header(default="")):
    if not hmac.compare_digest(authorization, f"Bearer {TOKEN}"):
        raise HTTPException(401, "Thiếu hoặc sai bearer token")


class StepBody(BaseModel):
    airflow_run_id: str = "manual"


@app.on_event("startup")
def _init():
    m = c.get_json("manifests/latest.json")
    if m:
        c.GOLD_VERSION.set(m["gold_version"])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/steps/{step}", dependencies=[Depends(auth)])
def run_step(step: str, body: StepBody = StepBody()):
    if step not in STEP_FN:
        raise HTTPException(404, f"Không có bước {step}")
    with c.LOCK:
        try:
            out = STEP_FN[step](body.airflow_run_id)
        except HTTPException as e:
            c.STEPS.labels(step, "contract_failed" if e.status_code == 422 else "error").inc(); raise
        except Exception:
            c.STEPS.labels(step, "error").inc(); raise
        c.STEPS.labels(step, "ok").inc()
        return out


@app.get("/publication", dependencies=[Depends(auth)])
def publication():
    m = c.get_json("manifests/latest.json")
    if not m:
        raise HTTPException(404, "Chưa công bố Gold")
    return m


def _published():
    m = c.get_json("manifests/latest.json")
    if not m:
        raise HTTPException(503, "Chưa công bố Gold")
    return m["gold_version"]


@app.get("/facts/{account_id}", dependencies=[Depends(auth)])
def facts(account_id: str):
    v = _published()  # luôn đọc đúng phiên bản đã công bố, không đọc bản Gold chưa công bố
    for r in c.read_table("gold/account_facts", v).to_pylist():
        if r["account_id"] == account_id:
            return {**r, "gold_version": v}
    raise HTTPException(404, f"Không có khách {account_id} trong Gold v{v}")


@app.get("/gold/region_summary", dependencies=[Depends(auth)])
def region_summary():
    v = _published()
    return {"gold_version": v, "rows": c.read_table("gold/region_summary", v).to_pylist()}


@app.get("/tables", dependencies=[Depends(auth)])
def tables():
    out = {}
    for p in TABLES:
        t = c.read_table(p)
        if t is not None:
            out[p] = {"version": c.table_version(p), "rows": t.num_rows}
    return out


@app.get("/lineage/events", dependencies=[Depends(auth)])
def lineage(limit: int = 20):
    import datetime as dt
    keys = []
    for d in range(3):
        day = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=d)).strftime("%Y%m%d")
        keys += sorted(c.list_keys(f"lineage/{day}/"), reverse=True)
        if len(keys) >= limit:
            break
    return {"events": [c.get_json(k) for k in keys[:max(1, min(limit, 200))]]}
