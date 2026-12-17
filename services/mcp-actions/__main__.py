"""mcp-actions: thao tác ghi duy nhất, có idempotency. Vai agent_app chỉ được INSERT erp.credit_requests."""
import hashlib, os, re

import psycopg
from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError

from common import mcpbase

S = "mcp-actions"
mcp = mcpbase.make_server(S)
DSN = f"host=postgres dbname=capstone user=agent_app password={os.environ['APP_DB_PASSWORD']}"
MAX_VND = 5_000_000_000


def request_id(key):  # suy ra từ key; cộng 1.000.000 để không đụng mã R-1.. của dữ liệu mẫu
    return f"R-{1_000_000 + int(hashlib.sha256(key.encode()).hexdigest()[:12], 16) % 10**9}"


@mcp.tool()
def create_credit_request(ctx: Context, account_id: str, requested_vnd: int, reason: str, idempotency_key: str) -> dict:
    """GHI yêu cầu nâng hạn mức vào ERP (trạng thái submitted). Chỉ gọi khi người dùng đã nêu rõ mã khách C-xxxx, số tiền (VND, > 0 và <= 5 tỷ), lý do, và đã được người có quyền duyệt. Chỉ analyst/admin. Gọi lại cùng idempotency_key không tạo thêm dòng."""
    mcpbase.authorize(ctx, S, "create_credit_request")
    if not re.fullmatch(r"C-[0-9]+", account_id or ""):
        raise ToolError("account_id phải có dạng C-<số>")
    if not 0 < requested_vnd <= MAX_VND:
        raise ToolError("requested_vnd phải trong khoảng (0, 5.000.000.000]")
    if not reason or not reason.strip() or len(reason) > 500:
        raise ToolError("reason bắt buộc, tối đa 500 ký tự")
    if not 8 <= len(idempotency_key or "") <= 80:
        raise ToolError("idempotency_key dài 8-80 ký tự")
    with psycopg.connect(DSN) as conn, conn.transaction():
        if not conn.execute("SELECT 1 FROM crm.accounts WHERE id=%s", [account_id]).fetchone():
            raise ToolError(f"Không tồn tại khách hàng {account_id}")
        row = conn.execute("INSERT INTO erp.credit_requests(id,account_id,requested_vnd,reason,status,idempotency_key) "
                           "VALUES (%s,%s,%s,%s,'submitted',%s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id, status",
                           [request_id(idempotency_key), account_id, requested_vnd, reason.strip(), idempotency_key]).fetchone()
        if row:
            return {"request_id": row[0], "status": row[1], "created": True, "idempotent_replay": False}
        rid, status, acc, amount = conn.execute("SELECT id, status, account_id, requested_vnd FROM erp.credit_requests WHERE idempotency_key=%s",
                                                [idempotency_key]).fetchone()
        if (acc, amount) != (account_id, requested_vnd):
            raise ToolError("idempotency_key đã dùng cho một yêu cầu khác")
        return {"request_id": rid, "status": status, "created": False, "idempotent_replay": True}


mcpbase.serve(mcp)
