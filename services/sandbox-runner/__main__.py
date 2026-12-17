"""sandbox-runner: chạy Python lạ trong container tạm, đã cứng hóa. Người gọi KHÔNG chọn được image/mount/mạng.
Rủi ro đã biết: runner mount docker.sock (ai chiếm runner là điều khiển được Docker host) - chỉ dùng cho lab một người."""
import hmac, os, time

import docker, uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, Field

IMAGE, TIMEOUT = "python:3.12-slim", 10
TOKEN = os.environ["SANDBOX_TOKEN"]
RUNS = Counter("day28_sandbox_runs_total", "Lần chạy sandbox", ["outcome"])
client = docker.from_env()
app = FastAPI(title="sandbox-runner")


def runtime_name():
    return "runsc" if "runsc" in client.info().get("Runtimes", {}) else "runc"


def run(code):
    start = time.time()
    c = client.containers.create(
        IMAGE, ["python", "-I", "-c", code], runtime=runtime_name(), network_mode="none", read_only=True, cap_drop=["ALL"],
        security_opt=["no-new-privileges"], pids_limit=64, mem_limit="128m", memswap_limit="128m", nano_cpus=500_000_000,
        user="65534:65534", tmpfs={"/tmp": "rw,noexec,nosuid,size=16m"}, labels={"vin-day28.sandbox": "1"})
    timed_out, exit_code, oom = False, 137, False
    try:
        c.start()
        try:
            exit_code = c.wait(timeout=TIMEOUT)["StatusCode"]
        except Exception:
            timed_out = True
            c.kill()
        c.reload()
        oom = bool(c.attrs["State"].get("OOMKilled"))
        out = c.logs(stdout=True, stderr=False).decode("utf-8", "replace")[:4000]
        err = c.logs(stdout=False, stderr=True).decode("utf-8", "replace")[-2000:]
        rt = c.attrs["HostConfig"].get("Runtime") or "runc"
    finally:
        c.remove(force=True)
    RUNS.labels("timeout" if timed_out else "ok" if exit_code == 0 else "error").inc()
    return {"exit_code": exit_code, "timed_out": timed_out, "stdout": out, "stderr": err, "oom_killed": oom, "runtime": rt,
            "seconds": round(time.time() - start, 2)}


def auth(authorization: str = Header(default="")):
    if not hmac.compare_digest(authorization, f"Bearer {TOKEN}"):
        raise HTTPException(401, "Thiếu hoặc sai bearer token")


class Code(BaseModel):
    code: str = Field(min_length=1, max_length=8000)


@app.post("/run", dependencies=[Depends(auth)])
def run_code(body: Code):
    return run(body.code)


@app.get("/probe", dependencies=[Depends(auth)])
def probe():
    r = run("import platform; print(platform.uname().release)")
    return {"kernel": r["stdout"].strip(), "runtime": r["runtime"]}


@app.get("/health")
def health():
    client.ping()
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")
