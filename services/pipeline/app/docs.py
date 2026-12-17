"""Tài liệu chính sách: JSON -> Bronze -> Silver -> contract -> embed (LiteLLM alias embed) -> Qdrant `docs`."""
import glob, hashlib, json, os, time, uuid
import duckdb, httpx, pyarrow as pa
from fastapi import HTTPException
from . import common as c
from .steps import run_contract

DOCS_DIR = os.environ.get("DOCS_DIR", "/data/docs")
QDRANT = os.environ["QDRANT_URL"]; QH = {"api-key": os.environ["QDRANT_API_KEY"]}
LITELLM = os.environ["LITELLM_URL"]; LKEY = os.environ["KEY_PIPELINE"]
RANK = {"viewer": 0, "analyst": 1, "admin": 2}
DB_SCHEMA = pa.schema([("doc_id", pa.string()), ("op", pa.string()), ("raw_json", pa.string()), ("content_hash", pa.string()), ("ingested_ms", pa.int64())])


def docs_bronze(run_id):
    with c.Lineage("docs_bronze", run_id, [DOCS_DIR], ["bronze/docs"]) as lg:
        files = {}
        for f in sorted(glob.glob(os.path.join(DOCS_DIR, "*.json"))):
            raw = open(f, "rb").read(); files[os.path.basename(f)[:-5]] = (raw.decode("utf-8"), hashlib.sha256(raw).hexdigest())
        cur = {}
        b = c.read_table("bronze/docs")
        if b is not None:
            con = duckdb.connect(); con.register("b", b)
            for d, op, h in con.execute("SELECT doc_id, op, content_hash FROM (SELECT *, row_number() OVER (PARTITION BY doc_id ORDER BY ingested_ms DESC, op DESC) rn FROM b) WHERE rn=1").fetchall():
                cur[d] = (op, h)
        now, rows = int(time.time() * 1000), []
        for d, (raw, h) in files.items():
            if cur.get(d) != ("upsert", h):
                rows.append({"doc_id": d, "op": "upsert", "raw_json": raw, "content_hash": h, "ingested_ms": now})
        for d, (op, _) in cur.items():
            if op == "upsert" and d not in files:
                rows.append({"doc_id": d, "op": "delete", "raw_json": None, "content_hash": None, "ingested_ms": now})
        if rows:
            c.append("bronze/docs", pa.Table.from_pylist(rows, schema=DB_SCHEMA))
        lg.rows = len(rows)
        return {"changed": bool(rows), "rows": len(rows)}


def docs_silver(run_id):
    b = c.read_table("bronze/docs")
    if b is None:
        return {"changed": False, "rows": 0}
    with c.Lineage("docs_silver", run_id, ["bronze/docs"], ["silver/documents"]) as lg:
        con = duckdb.connect(); con.register("b", b)
        f = lambda k: f"json_extract_string(raw_json,'$.{k}')"
        t = c.arrow(con.execute(f"SELECT {f('id')} AS id, {f('title')} AS title, {f('category')} AS category, {f('min_role')} AS min_role, {f('content')} AS content, content_hash "
                        "FROM (SELECT *, row_number() OVER (PARTITION BY doc_id ORDER BY ingested_ms DESC, op DESC) rn FROM b) WHERE rn=1 AND op='upsert' ORDER BY id"))
        lg.rows = t.num_rows
        return {"changed": c.write_if_changed("silver/documents", t), "rows": t.num_rows}


def docs_contract(run_id):
    return run_contract(run_id, ["silver-docs.yaml"], ["documents"], "docs_contract")


def _q(method, path, **kw):
    r = httpx.request(method, QDRANT + path, headers=QH, timeout=60, **kw)
    if r.status_code >= 400:
        raise HTTPException(502, f"Qdrant {r.status_code}: {r.text[:200]}")
    return r.json()


def _embed(texts):
    r = httpx.post(LITELLM + "/v1/embeddings", headers={"Authorization": f"Bearer {LKEY}"}, timeout=120, json={"model": "embed", "input": texts})
    if r.status_code != 200:
        raise HTTPException(502, f"LiteLLM embed {r.status_code}: {r.text[:200]}")
    return [d["embedding"] for d in r.json()["data"]]


def docs_embed(run_id):
    t = c.read_table("silver/documents")
    if t is None:
        raise HTTPException(409, "Chưa có silver/documents")
    with c.Lineage("docs_embed", run_id, ["silver/documents"], ["qdrant:docs"]) as lg:
        if httpx.get(QDRANT + "/collections/docs", headers=QH, timeout=30).status_code == 404:
            _q("PUT", "/collections/docs", json={"vectors": {"size": 384, "distance": "Cosine"}})
            _q("PUT", "/collections/docs/index", json={"field_name": "min_role_rank", "field_schema": "integer"})
        have, off = {}, None
        while True:
            r = _q("POST", "/collections/docs/points/scroll", json={"limit": 256, "with_payload": ["doc_id", "content_hash"], "with_vector": False, **({"offset": off} if off else {})})["result"]
            for p in r["points"]:
                have[p["payload"]["doc_id"]] = (p["id"], p["payload"].get("content_hash"))
            off = r.get("next_page_offset")
            if not off:
                break
        docs = t.to_pylist(); ids = {d["id"] for d in docs}
        todo = [d for d in docs if have.get(d["id"], (None, None))[1] != d["content_hash"]]
        gone = [pid for did, (pid, _) in have.items() if did not in ids]
        for i in range(0, len(todo), 16):
            batch = todo[i:i + 16]
            vecs = _embed([f"{d['title']}. {d['content']}" for d in batch])
            _q("PUT", "/collections/docs/points?wait=true", json={"points": [
                {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, d["id"])), "vector": v,
                 "payload": {"doc_id": d["id"], "title": d["title"], "category": d["category"], "min_role": d["min_role"],
                             "min_role_rank": RANK[d["min_role"]], "content": d["content"], "content_hash": d["content_hash"]}}
                for d, v in zip(batch, vecs)]})
        if gone:
            _q("POST", "/collections/docs/points/delete?wait=true", json={"points": gone})
        lg.rows = len(docs)
        return {"changed": bool(todo or gone), "upserted": len(todo), "deleted": len(gone), "total": len(docs)}
