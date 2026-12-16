"""Khung MCP server (streamable HTTP, stateless): /mcp bắt buộc JWT hợp lệ; mỗi tool kiểm quyền lại."""
import json, logging
import uvicorn
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from starlette.responses import JSONResponse, Response

from . import auth

CALLS = Counter("day28_mcp_tool_calls_total", "Lời gọi công cụ MCP", ["server", "tool", "outcome"])


class RequireJWT:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/mcp"):
            hdr = dict(scope["headers"]).get(b"authorization", b"").decode()
            try:
                auth.bearer(hdr)
            except auth.AuthError as e:
                return await JSONResponse({"error": str(e)}, status_code=401)(scope, receive, send)
        await self.app(scope, receive, send)


def make_server(name):
    mcp = FastMCP(name, stateless_http=True, json_response=True, host="0.0.0.0", port=8000)

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_):
        return JSONResponse({"status": "ok"})

    @mcp.custom_route("/metrics", methods=["GET"])
    async def metrics(_):
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return mcp


def authorize(ctx: Context, server, tool):
    """Đọc JWT từ header request MCP (không bao giờ từ tham số tool) và kiểm ma trận quyền."""
    try:
        claims = auth.bearer(ctx.request_context.request.headers.get("authorization"))
    except auth.AuthError as e:
        CALLS.labels(server, tool, "unauthenticated").inc()
        raise ToolError(f"TỪ CHỐI (401): {e}")
    if claims["role"] not in auth.TOOL_ROLES[tool]:
        CALLS.labels(server, tool, "denied").inc()
        raise ToolError(f"TỪ CHỐI (403): vai trò '{claims['role']}' không được dùng công cụ {tool}")
    CALLS.labels(server, tool, "allowed").inc()
    return claims


def serve(mcp):
    logging.getLogger("httpx").setLevel(logging.WARNING)
    uvicorn.run(RequireJWT(mcp.streamable_http_app()), host="0.0.0.0", port=8000, log_level="warning")
