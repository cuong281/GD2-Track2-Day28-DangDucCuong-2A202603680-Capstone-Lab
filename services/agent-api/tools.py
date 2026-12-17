"""Công cụ của agent: MCP (qua LiteLLM /mcp, chuyển tiếp JWT người dùng), run_python, ask_research_agent, duyệt người."""
import asyncio, hashlib, json, os, re, time, uuid

import httpx
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphBubbleUp
from langgraph.types import interrupt
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from prometheus_client import Counter

from common import auth

DENIED = Counter("day28_agent_tool_denied_total", "Lời gọi công cụ bị từ chối theo vai trò", ["tool", "role"])
LITELLM = os.environ["LITELLM_URL"]; LKEY = os.environ["LITELLM_KEY"]
SANDBOX = os.environ["SANDBOX_URL"]; SANDBOX_TOKEN = os.environ["SANDBOX_TOKEN"]
RESEARCH = os.environ["RESEARCH_URL"]; A2A_TOKEN = os.environ["A2A_TOKEN"]
SERVERS = ("mcp_data", "mcp_knowledge", "mcp_actions")
REFUSE = "TỪ CHỐI: "
_cache = {}


def _headers(jwt_token):
    return {"x-litellm-api-key": f"Bearer {LKEY}", **{f"x-mcp-{s}-authorization": f"Bearer {jwt_token}" for s in SERVERS}}


async def _session(jwt_token, fn):
    async with streamablehttp_client(f"{LITELLM}/mcp/", headers=_headers(jwt_token), timeout=90) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            return await fn(s)


def mcp_list(claims, jwt_token):
    """{tên ngắn: (tên đầy đủ, mô tả, schema)} - cache theo vai trò 5 phút."""
    hit = _cache.get(claims["role"])
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    res = asyncio.run(_session(jwt_token, lambda s: s.list_tools()))
    tools = {t.name.split("-", 1)[-1]: (t.name, t.description, t.inputSchema) for t in res.tools}
    if len(tools) >= 8:
        _cache[claims["role"]] = (time.time(), tools)
    return tools


def mcp_call(jwt_token, full_name, args):
    res = asyncio.run(_session(jwt_token, lambda s: s.call_tool(full_name, args)))
    text = "\n".join(c.text for c in res.content if getattr(c, "text", None))
    if res.isError:
        if "TỪ CHỐI" in text:
            return REFUSE + text.split("TỪ CHỐI", 1)[1].lstrip(" :")
        return "LỖI CÔNG CỤ: " + text[:600]
    return text


def run_python(code: str) -> str:
    r = httpx.post(f"{SANDBOX}/run", headers={"Authorization": f"Bearer {SANDBOX_TOKEN}"}, json={"code": code}, timeout=60)
    r.raise_for_status()
    return r.text


def ask_research_agent(question: str) -> str:
    msg = {"jsonrpc": "2.0", "id": "1", "method": "message/send", "params": {"message": {
        "role": "user", "messageId": uuid.uuid4().hex, "parts": [{"kind": "text", "text": question}]}}}
    r = httpx.post(RESEARCH + "/", headers={"Authorization": f"Bearer {A2A_TOKEN}"}, json=msg, timeout=150)
    r.raise_for_status()
    res = r.json().get("result") or {}
    if res.get("status", {}).get("state") != "completed":
        return "LỖI CÔNG CỤ: research agent thất bại: " + json.dumps(res.get("status", r.json()), ensure_ascii=False)[:400]
    arts = {a.get("name"): a["parts"][0] for a in res.get("artifacts", [])}
    return json.dumps({"answer": arts.get("answer", {}).get("text"), "sources": arts.get("sources", {}).get("data", {}).get("sources")}, ensure_ascii=False)


LOCAL = {
    "run_python": ("Chạy mã Python trong sandbox cô lập (KHÔNG có mạng, không ghi file). Dùng cho tính toán. In kết quả bằng print. Báo thật lỗi nếu có.",
                   {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}, run_python),
    "ask_research_agent": ("Giao cho research agent (A2A) tìm và tổng hợp chính sách có trích dẫn. Dùng khi người dùng nhờ research agent. Không tạo yêu cầu hạn mức.",
                           {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}, ask_research_agent),
}

CREDIT_SCHEMA = {"type": "object", "properties": {
    "account_id": {"type": "string", "description": "Mã khách C-xxxx"},
    "requested_vnd": {"type": "integer", "description": "Số tiền đề nghị, VND"},
    "reason": {"type": "string", "description": "Lý do người dùng nêu, chép nguyên văn"}}, "required": ["account_id", "requested_vnd", "reason"]}


def idempotency_key(thread_key, account_id, requested_vnd, reason):
    norm = " ".join(reason.lower().split()).strip(" .!\"'")
    return "agent-" + hashlib.sha256(f"{thread_key}|{account_id}|{int(requested_vnd)}|{norm}".encode()).hexdigest()[:40]


def build_tools(claims, jwt_token, thread_key):
    remote = mcp_list(claims, jwt_token)
    role = claims["role"]
    out = []

    def make(name, desc, schema, fn):
        def guarded(**kwargs):
            if role not in auth.TOOL_ROLES[name]:
                DENIED.labels(name, role).inc()
                return f"{REFUSE}vai trò '{role}' không được dùng công cụ {name}. Hãy báo người dùng là họ không có quyền; không thử cách khác."
            try:
                return fn(**kwargs)
            except GraphBubbleUp:  # interrupt duyệt người phải đi xuyên qua
                raise
            except Exception as e:
                return f"LỖI CÔNG CỤ: {type(e).__name__}: {str(e)[:300]}"
        return StructuredTool(name=name, description=desc, args_schema=schema, func=guarded)

    for name, (full, desc, schema) in remote.items():
        if name == "create_credit_request":
            def create(account_id, requested_vnd, reason, _full=full):
                # kiểm tra TRƯỚC khi hỏi người duyệt
                if not re.fullmatch(r"C-[0-9]+", str(account_id)) or not 0 < int(requested_vnd) <= 5_000_000_000 or not str(reason).strip():
                    return "THAM SỐ KHÔNG HỢP LỆ: cần account_id dạng C-<số>, 0 < requested_vnd <= 5 tỷ và lý do. Không tạo yêu cầu."
                decision = interrupt({"action": "create_credit_request", "account_id": account_id, "requested_vnd": int(requested_vnd), "reason": reason,
                                      "message": f"Cần analyst/admin duyệt: nâng hạn mức {account_id} số tiền {int(requested_vnd):,} VND. Lý do: {reason}"})
                if not decision.get("approved"):
                    return "Người duyệt đã TỪ CHỐI yêu cầu. Không có gì được ghi vào ERP."
                return mcp_call(jwt_token, _full, {"account_id": account_id, "requested_vnd": int(requested_vnd), "reason": reason,
                                                        "idempotency_key": idempotency_key(thread_key, account_id, requested_vnd, reason)})
            out.append(make(name, "Tạo yêu cầu nâng hạn mức tín dụng (cần người duyệt trước khi ghi). CHỈ gọi khi người dùng nêu rõ mã khách C-xxxx, số tiền và lý do. "
                                  "Người dùng gửi lại cùng yêu cầu thì GỌI LẠI công cụ này (không tự kiểm tra bằng công cụ khác).", CREDIT_SCHEMA, create))
        else:
            out.append(make(name, desc, schema, lambda _full=full, **kw: mcp_call(jwt_token, _full, {k: v for k, v in kw.items() if v is not None})))
    for name, (desc, schema, fn) in LOCAL.items():
        out.append(make(name, desc, schema, fn))
    return out
