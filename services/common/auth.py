"""JWT dùng chung (HS256, iss=vin-day28) và ma trận quyền công cụ. Mỗi service TỰ verify, không tin nhau."""
import os, time
import jwt

ISS = "vin-day28"
ROLES = {"viewer", "analyst", "admin", "research"}
RANK = {"viewer": 0, "analyst": 1, "admin": 2, "research": 0}  # mức tài liệu được xem
ALL_USERS = {"viewer", "analyst", "admin"}
TOOL_ROLES = {
    "describe_dataset": ALL_USERS | {"research"},
    "read_crm": ALL_USERS,
    "read_erp": {"analyst", "admin"},
    "query_gold": ALL_USERS,
    "get_lineage": ALL_USERS,
    "search_documents": ALL_USERS | {"research"},
    "get_document": ALL_USERS | {"research"},
    "create_credit_request": {"analyst", "admin"},
    "run_python": ALL_USERS,
    "ask_research_agent": {"analyst", "admin"},
}


class AuthError(Exception):
    pass


def issue(sub, role, ttl=3600):
    now = int(time.time())
    return jwt.encode({"iss": ISS, "sub": sub, "role": role, "iat": now, "exp": now + ttl}, os.environ["JWT_SECRET"], algorithm="HS256")


def verify(token):
    try:
        c = jwt.decode(token, os.environ["JWT_SECRET"], algorithms=["HS256"], issuer=ISS, options={"require": ["exp", "sub", "role", "iss"]})
    except jwt.PyJWTError as e:
        raise AuthError(f"token không hợp lệ: {type(e).__name__}")
    if c["role"] not in ROLES:
        raise AuthError("vai trò không hợp lệ")
    return c


def bearer(header_value):
    if not header_value or not header_value.lower().startswith("bearer "):
        raise AuthError("thiếu Authorization: Bearer")
    return verify(header_value.split(" ", 1)[1].strip())
