"""mcp-data: đọc CRM/ERP (Postgres, vai agent_app) và Gold/lineage (API pipeline). Chỉ đọc."""
import os
from typing import Literal, Optional

import httpx, psycopg
from psycopg.rows import dict_row
from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError

from common import mcpbase

S = "mcp-data"
mcp = mcpbase.make_server(S)
PIPE = os.environ["PIPELINE_URL"]; PH = {"Authorization": f"Bearer {os.environ['PIPELINE_TOKEN']}"}
DSN = f"host=postgres dbname=capstone user=agent_app password={os.environ['APP_DB_PASSWORD']}"

DATASETS = {
    "crm.accounts": "Khách hàng: id (C-xxxx), display_name, region, segment (sme|mid|enterprise), status, credit_vnd (hạn mức, VND), updated_at",
    "erp.orders": "Đơn hàng: id (O-xxxx), account_id, amount_vnd, status (draft|confirmed|paid)",
    "erp.credit_requests": "Yêu cầu hạn mức: id (R-xxxx), account_id, requested_vnd, reason, status (submitted|approved|rejected)",
    "gold.account_facts": "Tổng hợp theo khách: credit_vnd, confirmed_orders, confirmed_total_vnd (chỉ đơn confirmed), open_requests; kèm gold_version",
    "gold.region_summary": "Tổng hợp theo vùng; kèm gold_version",
}


def query(sql, params):
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        rows = conn.execute(sql, params).fetchall()
    for r in rows:
        r.pop("idempotency_key", None)
        if r.get("updated_at"):
            r["updated_at"] = r["updated_at"].isoformat()
    return rows


def pipe(path):
    r = httpx.get(PIPE + path, headers=PH, timeout=60)
    if r.status_code == 404:
        raise ToolError(r.json().get("detail", "không tìm thấy"))
    r.raise_for_status()
    return r.json()


@mcp.tool()
def describe_dataset(ctx: Context, name: Optional[str] = None) -> dict:
    """Mô tả các bộ dữ liệu (bảng CRM/ERP, Gold) và ý nghĩa cột. Dùng khi chưa biết dữ liệu nào có. name: tên bảng, bỏ trống để xem tất cả."""
    mcpbase.authorize(ctx, S, "describe_dataset")
    if name and name not in DATASETS:
        raise ToolError(f"Không có bộ dữ liệu '{name}'. Có: {', '.join(DATASETS)}")
    return {"datasets": {name: DATASETS[name]} if name else DATASETS}


@mcp.tool()
def read_crm(ctx: Context, account_id: Optional[str] = None, region: Optional[str] = None, segment: Optional[str] = None, limit: int = 20) -> dict:
    """Đọc hồ sơ khách hàng từ CRM (dữ liệu hiện tại): tên, vùng, phân khúc, trạng thái, hạn mức tín dụng credit_vnd. Dùng cho câu hỏi về thông tin/hạn mức của khách. account_id dạng C-1001."""
    mcpbase.authorize(ctx, S, "read_crm")
    where, params = [], []
    for col, val in (("id", account_id), ("region", region), ("segment", segment)):
        if val:
            where.append(f"{col} = %s"); params.append(val)
    sql = "SELECT id, display_name, region, segment, status, credit_vnd, updated_at FROM crm.accounts"
    if where:
        sql += " WHERE " + " AND ".join(where)
    params.append(max(1, min(limit, 100)))
    return {"rows": query(sql + " ORDER BY id LIMIT %s", params)}


@mcp.tool()
def read_erp(ctx: Context, account_id: Optional[str] = None, kind: Literal["orders", "credit_requests"] = "orders", status: Optional[str] = None, limit: int = 20) -> dict:
    """Đọc ERP: đơn hàng (kind=orders) hoặc yêu cầu nâng hạn mức (kind=credit_requests), lọc theo account_id và status. Chỉ analyst/admin."""
    mcpbase.authorize(ctx, S, "read_erp")
    table, cols = (("erp.orders", "id, account_id, amount_vnd, status, updated_at") if kind == "orders"
                   else ("erp.credit_requests", "id, account_id, requested_vnd, reason, status, updated_at"))
    where, params = [], []
    for col, val in (("account_id", account_id), ("status", status)):
        if val:
            where.append(f"{col} = %s"); params.append(val)
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    total = query(f"SELECT count(*) AS n FROM {table}{cond}", params)[0]["n"]
    rows = query(f"SELECT {cols} FROM {table}{cond} ORDER BY updated_at DESC LIMIT %s", params + [max(1, min(limit, 100))])
    return {"kind": kind, "total_matching": total, "rows": rows}


@mcp.tool()
def query_gold(ctx: Context, view: Literal["account_facts", "region_summary"] = "account_facts", account_id: Optional[str] = None) -> dict:
    """Số liệu tổng hợp đã công bố (Gold): doanh thu xác nhận (confirmed_total_vnd), số đơn xác nhận, yêu cầu đang mở. view=account_facts cần account_id; view=region_summary theo vùng. Kết quả có gold_version: phải nêu khi trích số."""
    mcpbase.authorize(ctx, S, "query_gold")
    if view == "region_summary":
        return pipe("/gold/region_summary")
    if not account_id:
        raise ToolError("view=account_facts cần account_id")
    return pipe(f"/facts/{account_id}")


@mcp.tool()
def get_lineage(ctx: Context, limit: int = 10) -> dict:
    """Nguồn gốc dữ liệu: phiên bản Gold đang công bố, thời điểm công bố, và các bước pipeline gần nhất (lineage). Dùng khi hỏi dữ liệu lấy từ đâu / phiên bản nào."""
    mcpbase.authorize(ctx, S, "get_lineage")
    ev = pipe(f"/lineage/events?limit={max(1, min(limit, 50))}")["events"]
    pub = pipe("/publication")
    return {"publication": pub, "events": [{"job": e["job"]["name"], "type": e["eventType"], "time": e["eventTime"],
                                            "rows": next((o.get("outputFacets", {}).get("outputStatistics", {}).get("rowCount") for o in e.get("outputs", [])), None)} for e in ev]}


mcpbase.serve(mcp)
