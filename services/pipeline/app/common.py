"""Cấu hình, S3/Delta, lineage OpenLineage, metrics dùng chung. Trạng thái pipeline chỉ nằm trong Delta/S3."""
import datetime as dt, hashlib, json, os, threading, time, uuid
import boto3, pyarrow as pa
from botocore.config import Config
from botocore.exceptions import ClientError
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError
from prometheus_client import Counter, Gauge

E = os.environ
BUCKET = "lake"
STORAGE = {"AWS_ENDPOINT_URL": E["S3_ENDPOINT"], "AWS_ACCESS_KEY_ID": E["S3_ACCESS_KEY"], "AWS_SECRET_ACCESS_KEY": E["S3_SECRET_KEY"],
           "AWS_REGION": "us-east-1", "AWS_ALLOW_HTTP": "true", "AWS_S3_ALLOW_UNSAFE_RENAME": "true"}
LOCK = threading.Lock()  # một bước chạy tại một thời điểm (max_active_runs=1 ở Airflow, đây là lớp bảo vệ thứ hai)

STEPS = Counter("day28_pipeline_steps_total", "Số lần chạy bước pipeline", ["step", "outcome"])
CONTRACT_FAIL = Counter("day28_pipeline_contract_failures_total", "Vi phạm hợp đồng/envelope", ["kind"])
GOLD_VERSION = Gauge("day28_pipeline_gold_version", "Phiên bản Gold đã công bố")
CDC_DELAY = Gauge("day28_pipeline_cdc_delay_seconds", "Độ trễ CDC (nhập Bronze - sự kiện nguồn)")
BRONZE_HEARTBEAT = Gauge("day28_pipeline_bronze_heartbeat_timestamp_seconds", "Nhịp tim: lần gần nhất bước bronze chạy xong")
_last_publish = {"t": None}
PUBLISHED_SECONDS = Gauge("day28_pipeline_published_seconds", "Số giây kể từ lần công bố Gold gần nhất")
PUBLISHED_SECONDS.set_function(lambda: (time.time() - _last_publish["t"]) if _last_publish["t"] else -1)

s3 = boto3.client("s3", endpoint_url=E["S3_ENDPOINT"], aws_access_key_id=E["S3_ACCESS_KEY"], aws_secret_access_key=E["S3_SECRET_KEY"],
                  region_name="us-east-1", config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3}))


def now_iso():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def uri(path):
    return f"s3://{BUCKET}/{path}"


def put_json(key, obj):
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8"), ContentType="application/json")


def get_json(key):
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise


def list_keys(prefix):
    out, tok = [], None
    while True:
        r = s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix, **({"ContinuationToken": tok} if tok else {}))
        out += [o["Key"] for o in r.get("Contents", [])]
        if not r.get("IsTruncated"):
            return out
        tok = r["NextContinuationToken"]


def delta(path):
    return DeltaTable(uri(path), storage_options=STORAGE)


def read_table(path, version=None):
    try:
        t = delta(path)
        if version is not None:
            t.load_as_version(version)
        return t.to_pyarrow_table()
    except TableNotFoundError:
        return None


def table_version(path):
    try:
        return delta(path).version()
    except TableNotFoundError:
        return None


def append(path, table):
    write_deltalake(uri(path), table, mode="append", storage_options=STORAGE)


def _digest(t):
    rows = sorted(json.dumps(r, sort_keys=True, default=str) for r in t.to_pylist())
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def write_if_changed(path, table):
    """Ghi đè bảng Delta chỉ khi nội dung đổi (chạy lại không tạo version mới). Trả True nếu có ghi."""
    cur = read_table(path)
    if cur is not None and cur.schema.equals(table.schema) and _digest(cur) == _digest(table):
        return False
    write_deltalake(uri(path), table, mode="overwrite", schema_mode="overwrite", storage_options=STORAGE)
    return True


class Lineage:
    """OpenLineage RunEvent START/COMPLETE/FAIL cho mỗi bước, kèm rowCount đầu ra."""
    def __init__(self, job, airflow_run_id, inputs, outputs):
        self.job, self.arid, self.inputs, self.outputs, self.rows = job, airflow_run_id, inputs, outputs, None
        self.run_id = str(uuid.uuid4())

    def _emit(self, typ, extra=None):
        ev = {"eventType": typ, "eventTime": now_iso(), "producer": "vin-day28/pipeline",
              "schemaURL": "https://openlineage.io/spec/1-0-5/OpenLineage.json#/definitions/RunEvent",
              "run": {"runId": self.run_id, "facets": {"airflow": {"run_id": self.arid}}},
              "job": {"namespace": "vin-day28", "name": self.job},
              "inputs": [{"namespace": f"s3://{BUCKET}", "name": n} for n in self.inputs],
              "outputs": [{"namespace": f"s3://{BUCKET}", "name": n,
                           **({"outputFacets": {"outputStatistics": {"rowCount": self.rows}}} if typ == "COMPLETE" and self.rows is not None else {})}
                          for n in self.outputs]}
        if extra:
            ev["run"]["facets"]["errorMessage"] = {"message": extra}
        day = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
        put_json(f"lineage/{day}/{int(time.time() * 1000)}-{self.job}-{typ}.json", ev)

    def __enter__(self):
        self._emit("START"); return self

    def __exit__(self, et, ev, tb):
        self._emit("FAIL" if et else "COMPLETE", str(getattr(ev, "detail", ev))[:300] if et else None)
        return False


def arrow(res):
    """Tương thích mọi phiên bản DuckDB: kết quả truy vấn -> pyarrow.Table."""
    return res.to_arrow_table() if hasattr(res, "to_arrow_table") else res.fetch_arrow_table()
