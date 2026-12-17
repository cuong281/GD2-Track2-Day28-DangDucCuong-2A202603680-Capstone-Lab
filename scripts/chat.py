#!/usr/bin/env python3
"""Gọi thử agent-api: chat.py <analyst|viewer> "<câu hỏi>" [thread_id]. Mật khẩu lấy từ .env, không in ra."""
import json, sys, urllib.error, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ENV = dict(l.strip().split("=", 1) for l in open(".env", encoding="utf-8") if "=" in l)


def req(path, body=None, tok=None):
    r = urllib.request.Request("http://127.0.0.1:28101" + path, data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + tok} if tok else {})})
    try:
        with urllib.request.urlopen(r, timeout=300) as x:
            return x.status, json.load(x)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


user = sys.argv[1]
tok = req("/auth/login", {"username": user, "password": ENV[user.upper() + "_PASSWORD"]})[1]["access_token"]
if sys.argv[2] == "probe":
    print(req("/sandbox/probe", tok=tok))
else:
    print(json.dumps(req("/chat", {"message": sys.argv[2], **({"thread_id": sys.argv[3]} if len(sys.argv) > 3 else {})}, tok), ensure_ascii=False)[:900])
