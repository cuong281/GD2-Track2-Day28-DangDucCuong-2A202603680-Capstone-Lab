"""Hai DAG: dữ liệu (mỗi phút) và tài liệu (mỗi 10 phút). Dữ liệu KHÔNG đi qua Airflow, mỗi task chỉ gọi HTTP tới pipeline."""
import os
from datetime import datetime, timedelta

import requests
from airflow import DAG
from airflow.exceptions import AirflowFailException
from airflow.operators.python import PythonOperator, ShortCircuitOperator

URL = os.environ.get("PIPELINE_URL", "http://pipeline:8000")


def call(step, run_id):
    r = requests.post(f"{URL}/steps/{step}", json={"airflow_run_id": run_id},
                      headers={"Authorization": f"Bearer {os.environ['PIPELINE_TOKEN']}"}, timeout=600)
    if r.status_code == 422:  # vi phạm hợp đồng: fail NGAY, không retry
        raise AirflowFailException(f"{step}: {r.text[:1500]}")
    r.raise_for_status()
    out = r.json()
    print(out)
    return out


def step_task(task_id, step, short_circuit=False):
    def _run(run_id, **_):
        out = call(step, run_id)
        return bool(out.get("changed")) if short_circuit else out

    cls = ShortCircuitOperator if short_circuit else PythonOperator
    return cls(task_id=task_id, python_callable=_run)


DEFAULT = {"retries": 2, "retry_delay": timedelta(seconds=15)}
COMMON = dict(start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1, default_args=DEFAULT, is_paused_upon_creation=False)

with DAG("day28_data", schedule="* * * * *", **COMMON):
    (step_task("cdc_to_bronze", "bronze", short_circuit=True) >> step_task("bronze_to_silver", "silver")
     >> step_task("contract_check", "contract") >> step_task("silver_to_gold", "gold") >> step_task("publish", "publish"))

with DAG("day28_docs", schedule="*/10 * * * *", **COMMON):
    (step_task("docs_bronze", "docs_bronze") >> step_task("docs_silver", "docs_silver")
     >> step_task("docs_contract", "docs_contract") >> step_task("docs_embed", "docs_embed"))
