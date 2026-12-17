#!/usr/bin/env python3
"""Gọi API pipeline: pcall.py METHOD PATH [step-run-id]. Token lấy từ .env, không in ra."""
import json, os, sys, urllib.request, urllib.error
tok = os.environ["PIPELINE_TOKEN"]; method, path = sys.argv[1], sys.argv[2]
rq = urllib.request.Request("http://127.0.0.1:28116" + path, method=method, headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"},
                            data=json.dumps({"airflow_run_id": sys.argv[3] if len(sys.argv) > 3 else "manual"}).encode() if method == "POST" else None)
try:
    r = urllib.request.urlopen(rq, timeout=300); print(r.status, r.read().decode()[:1500])
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode()[:1500])
