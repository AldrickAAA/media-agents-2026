"""Controlador modular y reutilizable para Homework 3 (y base de M4 / Capstone).

Ejecuta sobre Nebius Serverless AI (`gpu-h100-sxm`, tarifa Spot, `--restart-policy never`):
- `check`: valida perfil CLI, bucket S3, recursos vivos, acceso al juez fijo y `orders_200.csv` ($0 GPU).
- `dry-run`: ejecuta `nebius ai job create --dry-run` para el Grupo 1 y muestra el plan de 8 grupos ($0 GPU).
- `run`: ejecuta los 8 shards de 25 órdenes, interrumpe el Grupo 1 rápidamente, reanuda solo
  con los IDs faltantes (`regenerated_count = 0`), recupera automáticamente cortes Spot en
  olas posteriores, controla `budget_usd` y `deadline_minutes`, revisa con el juez fijo
  (`google/gemma-3-27b-it`, sin fallback y sin envenenar caché ante errores de red) y genera
  `03-batch-scale/summary.json` + `outputs/hw3/runs/<run_id>/report_detailed.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError, model_validator

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from prepare_orders import (
    is_complete_png,
    make_order_brief,
    missing_orders,
    split_into_shards,
    write_orders_csv,
)

ORDERS_CSV = HERE / "orders_200.csv"
SUMMARY_PATH = HERE / "summary.json"
RUNS_ROOT = REPO_ROOT / "outputs" / "hw3" / "runs"

WORKER_IMAGE = "docker.io/mnrozhkov/santa-worker:v0.1.0"
PLATFORM = "gpu-h100-sxm"
PRESET = "1gpu-16vcpu-200gb"
DISK_SIZE = "100Gi"
JOB_TIMEOUT = "1h"
JOB_WAIT_SECONDS = 75 * 60
DEFAULT_SPOT_RATE_USD_H = 2.07
DEFAULT_BUDGET_USD = 4.00
DEFAULT_DEADLINE_MINUTES = 120.0
DEFAULT_INTERRUPT_AFTER = 2
MAX_SHARD_RETRIES = 2
REVIEW_RESERVE_USD = 0.001
EST_JOB_MINUTES = 7.5
TERMINAL_STATES = {"COMPLETED", "CANCELLED", "CANCELED", "FAILED", "ERROR", "DELETING"}

# Juez fijo sin FallbackModel (regla de calibración del Módulo 2.4 y 3.3).
JUDGE_MODEL = "google/gemma-3-27b-it"
JUDGE_INPUT_USD_PER_M = 0.10
JUDGE_OUTPUT_USD_PER_M = 0.30
JUDGE_INSTRUCTIONS = (
    "Review the illustration against the supplied brief. PASS only if everything "
    "under Must show is clearly visible and nothing under Must not show appears. "
    "Otherwise RETRY, list the problems and suggest a fix for the prompt."
)


class Review(BaseModel):
    """Veredicto tipado del juez visual."""

    verdict: Literal["PASS", "RETRY"]
    problems: list[str]
    fix: str

    @model_validator(mode="after")
    def retry_requires_reason(self) -> Review:
        if self.verdict == "RETRY" and not (self.problems and self.fix.strip()):
            raise ValueError("A RETRY needs at least one problem and a fix for the prompt.")
        return self


def load_project_env() -> None:
    """Carga variables locales desde `03-batch-scale/.env` o `02-media-agent/.env`."""
    for env_path in (HERE / ".env", REPO_ROOT / "02-media-agent" / ".env"):
        if env_path.is_file():
            load_dotenv(env_path, override=False)


def s3_verify_option() -> bool | str:
    """Respeta `AWS_CA_BUNDLE` / `SSL_CERT_FILE` si existe como archivo."""
    for var in ("AWS_CA_BUNDLE", "SSL_CERT_FILE"):
        candidate = os.getenv(var, "").strip()
        if candidate and Path(candidate).is_file():
            return candidate
    return True


def check_budget_admission(
    estimated_gpu_hours: float,
    spot_rate: float,
    num_orders: int,
    budget_usd: float,
    review_reserve_usd: float = REVIEW_RESERVE_USD,
) -> float:
    """Valida que la estimación de GPU + juez cabe en `budget_usd` antes de alquilar."""
    estimate = estimated_gpu_hours * spot_rate + num_orders * review_reserve_usd
    if estimate > budget_usd:
        raise ValueError(
            f"Estimación ${estimate:.4f} supera el presupuesto máximo de ${budget_usd:.4f}; "
            "no se envió ningún Job."
        )
    return round(estimate, 4)


def should_stop_before_next_wave(
    *,
    spent_gpu_usd: float,
    next_wave_jobs: int,
    spot_rate: float,
    num_orders: int,
    budget_usd: float,
    est_job_minutes: float = EST_JOB_MINUTES,
    review_reserve_usd: float = REVIEW_RESERVE_USD,
) -> bool:
    """Indica si lanzar la siguiente ola excedería `budget_usd` incluyendo la reserva del juez."""
    next_wave_est = next_wave_jobs * (est_job_minutes / 60.0) * spot_rate
    projected = spent_gpu_usd + next_wave_est + num_orders * review_reserve_usd
    return projected > budget_usd


def should_stop_for_deadline(
    first_created: datetime | None,
    now: datetime,
    deadline_minutes: float,
) -> bool:
    """Indica si el tiempo transcurrido desde el primer Job alcanzó `deadline_minutes`."""
    if first_created is None:
        return False
    return (now - first_created).total_seconds() / 60.0 >= deadline_minutes


def resolve_job_end_time(
    job_info_dict: dict[str, Any],
    operations_list: list[dict[str, Any]],
    observed_end: datetime,
) -> datetime:
    """Resuelve el fin real de un Job: `finished_at` -> operación cancel/create -> `observed_end`."""
    status = job_info_dict.get("status") or {}
    finished_raw = status.get("finished_at")
    if finished_raw:
        return datetime.fromisoformat(finished_raw)
    state = status.get("state")
    if state in {"CANCELLED", "CANCELED"}:
        for op in operations_list:
            if (op.get("description") or "").lower() == "cancel job" and op.get("finished_at"):
                return datetime.fromisoformat(op["finished_at"])
    if state in {"FAILED", "ERROR"}:
        for op in operations_list:
            if (op.get("description") or "").lower() == "create job" and op.get("finished_at"):
                return datetime.fromisoformat(op["finished_at"])
    return observed_end


def compute_wall_minutes(
    timings: dict[str, dict[str, str]],
    fallback_end: datetime,
    *,
    run_end: datetime | None = None,
) -> float:
    """Calcula minutos totales desde `min(created)` hasta `max(job_end, run_end)`."""
    if not timings:
        return 0.0
    starts = [datetime.fromisoformat(t["created"]) for t in timings.values()]
    ends = [
        datetime.fromisoformat(t.get("finished") or t.get("observed") or fallback_end.isoformat())
        for t in timings.values()
    ]
    if run_end is not None:
        ends.append(run_end)
    return max(0.0, (max(ends) - min(starts)).total_seconds() / 60.0)


def verify_fingerprints_unchanged(
    before: dict[str, dict[str, str]],
    after: dict[str, dict[str, str]],
) -> bool:
    """Confirma que todas las PNGs guardadas antes del corte conservan su SHA-256."""
    for order_id, meta in before.items():
        if order_id not in after:
            raise ValueError(f"Falta la imagen original tras el resume: {order_id}")
        if after[order_id]["sha256"] != meta["sha256"]:
            raise ValueError(f"La huella SHA-256 cambió tras el resume para: {order_id}")
    return True


def compute_hw3_summary(
    *,
    records: int,
    completed_records: int,
    outcome: str,
    job_ids: list[str],
    peak_parallel_jobs: int,
    actual_wall_min: float,
    gpu_cost_usd: float,
    judge_cost_usd: float,
    accepted_illustrations: int,
    reviewed_illustrations: int,
    completed_before_interruption: list[str],
    generated_on_resume: list[str],
) -> dict[str, Any]:
    """Construye el `summary.json` con las 12 claves exactas del template de HW3."""
    before_set = set(completed_before_interruption)
    resume_set = set(generated_on_resume)
    regenerated_count = len(before_set.intersection(resume_set))
    return {
        "records": records,
        "completed_records": completed_records,
        "outcome": outcome,
        "job_ids": list(job_ids),
        "peak_parallel_jobs": peak_parallel_jobs,
        "actual_wall_min": round(actual_wall_min, 2),
        "total_cost_usd": round(gpu_cost_usd + judge_cost_usd, 4),
        "accepted_illustrations": accepted_illustrations,
        "reviewed_illustrations": reviewed_illustrations,
        "completed_before_interruption": sorted(completed_before_interruption),
        "generated_on_resume": sorted(generated_on_resume),
        "regenerated_count": regenerated_count,
    }


def build_job_create_args(
    *,
    project_id: str,
    job_name: str,
    shard_path: Path,
    num_orders: int,
    bucket_id: str,
    region: str,
    out_prefix: str,
    timeout: str = JOB_TIMEOUT,
    subnet_id: str | None = None,
) -> list[str]:
    """Genera los argumentos seguros de `nebius ai job create` para el worker de HW3."""
    worker_args = (
        f"/app/batch_inference.py --kids /inputs/kids.csv --n {num_orders} "
        f"--step text --step illustration --out /data/{out_prefix} "
        f"--region {region} --platform {PLATFORM} --preset {PRESET} --billing preemptible"
    )
    args = [
        "ai",
        "job",
        "create",
        "--parent-id",
        project_id,
        "--name",
        job_name,
        "--image",
        WORKER_IMAGE,
        "--container-command",
        "python",
        "--args",
        worker_args,
        "--platform",
        PLATFORM,
        "--preset",
        PRESET,
        "--preemptible",
        "--follows-spot-price",
        "--disk-size",
        DISK_SIZE,
        "--timeout",
        timeout,
        "--restart-policy",
        "never",
        "--inject-file",
        f"{shard_path}:/inputs/kids.csv",
        "--volume",
        f"{bucket_id}:/data:rw",
    ]
    if subnet_id:
        args.extend(["--subnet-id", subnet_id])
    return args


def nebius_cli(*args: str) -> str:
    result = subprocess.run(["nebius", *args], check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result.stdout.strip()


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_orders(path: Path = ORDERS_CSV) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def get_cloud_context() -> dict[str, Any]:
    """Lee perfil `nebius`, bucket S3 y credenciales de almacenamiento."""
    load_project_env()
    bucket = os.getenv("BUCKET", "").strip()
    if not bucket:
        raise SystemExit("Falta BUCKET en 03-batch-scale/.env o 02-media-agent/.env")
    profile = nebius_cli("profile", "current")
    project_id = nebius_cli("config", "get", "parent-id")
    info = json.loads(
        nebius_cli(
            "storage",
            "bucket",
            "get-by-name",
            "--name",
            bucket,
            "--parent-id",
            project_id,
            "--format",
            "json",
        )
    )
    region = info["status"]["region"]
    bucket_id = info["metadata"]["id"]
    endpoint_url = os.getenv("S3_ENDPOINT_URL", f"https://storage.{region}.nebius.cloud")
    s3_client = boto3.client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        verify=s3_verify_option(),
    )
    s3_client.head_bucket(Bucket=bucket)
    return {
        "profile": profile,
        "project_id": project_id,
        "bucket": bucket,
        "bucket_id": bucket_id,
        "region": region,
        "endpoint_url": endpoint_url,
        "subnet_id": os.getenv("NEBIUS_SUBNET_ID") or None,
        "s3": s3_client,
    }


def _read_s3_object(s3_client: Any, bucket: str, key: str) -> bytes | None:
    try:
        obj = s3_client.get_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404", "NotFound"}:
            return None
        raise
    with obj["Body"] as stream:
        return stream.read()


def _list_picture_keys(s3_client: Any, bucket: str, prefix: str) -> list[str]:
    keys: list[str] = []
    paginator = s3_client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            if item["Key"].endswith("/illustration.png"):
                keys.append(item["Key"])
    return sorted(keys)


def _snapshot_complete_pngs(
    s3_client: Any, bucket: str, out_prefix: str
) -> dict[str, dict[str, str]]:
    """Lee cada PNG en S3, valida `IEND + verify + load` (512x512) y devuelve su SHA-256."""
    snap: dict[str, dict[str, str]] = {}
    for key in _list_picture_keys(s3_client, bucket, f"{out_prefix}/cards/"):
        data = _read_s3_object(s3_client, bucket, key)
        if data is None or not is_complete_png(data, expected_size=(512, 512)):
            continue
        order_id = key.split("/")[-2]
        snap[order_id] = {
            "key": key,
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    return snap


def _job_info(job_id: str) -> dict[str, Any]:
    return json.loads(nebius_cli("ai", "job", "get", job_id, "--format", "json"))


def _job_operations(job_id: str) -> list[dict[str, Any]]:
    raw = nebius_cli("ai", "job", "operation", "list", "--resource-id", job_id, "--format", "json")
    return json.loads(raw).get("operations", [])


def _submit_once(request_args: list[str], receipt_path: Path) -> str:
    """Envía el Job de forma atómica e idempotente incluso tras cortes durante la creación."""
    job_name = request_args[request_args.index("--name") + 1]
    project_id = request_args[request_args.index("--parent-id") + 1]

    if receipt_path.exists():
        saved = json.loads(receipt_path.read_text(encoding="utf-8"))
        if "job_id" in saved:
            return saved["job_id"]
        found = json.loads(
            nebius_cli(
                "ai",
                "job",
                "get-by-name",
                "--name",
                job_name,
                "--parent-id",
                project_id,
                "--format",
                "json",
            )
        )
        job_id = found["metadata"]["id"]
    else:
        nebius_cli(*request_args, "--dry-run")
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_json(receipt_path, {"name": job_name})
        op = json.loads(nebius_cli(*request_args, "--async", "--format", "json"))
        job_id = op["resource_id"]

    _atomic_write_json(
        receipt_path,
        {"name": job_name, "job_id": job_id, "submitted_at": datetime.now(UTC).isoformat()},
    )
    return job_id


def _record_job_timing(run_dir: Path, label: str, job_id: str) -> dict[str, str]:
    """Persiste el timing exacto del Job al alcanzar estado terminal."""
    timing_path = run_dir / "timings" / f"{label}.json"
    if timing_path.exists():
        return json.loads(timing_path.read_text(encoding="utf-8"))
    observed = datetime.now(UTC)
    info = _job_info(job_id)
    status = info.get("status") or {}
    state = status.get("state", "UNKNOWN")
    ops = _job_operations(job_id) if not status.get("finished_at") else []
    finished_dt = resolve_job_end_time(info, ops, observed)
    timing = {
        "id": job_id,
        "state": state,
        "created": info["metadata"]["created_at"],
        "finished": finished_dt.isoformat(),
        "observed": observed.isoformat(),
    }
    _atomic_write_json(timing_path, timing)
    return timing


def _wait_for_jobs(
    jobs: dict[str, str],
    run_dir: Path,
    poll_s: int = 15,
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    states: dict[str, str] = {}
    timings: dict[str, dict[str, str]] = {}
    last: dict[str, str] = {}
    deadline = time.monotonic() + JOB_WAIT_SECONDS
    while time.monotonic() < deadline:
        done = True
        for label, job_id in jobs.items():
            if label in timings:
                continue
            st = _job_info(job_id)["status"]["state"]
            states[label] = st
            if st in TERMINAL_STATES:
                timings[label] = _record_job_timing(run_dir, label, job_id)
            else:
                done = False
        if states != last:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] Estados: {states}", flush=True)
            last = dict(states)
        if done:
            return states, timings
        time.sleep(poll_s)
    raise TimeoutError(f"Se agotó espera de {JOB_WAIT_SECONDS}s para Jobs: {jobs}")


def _safe_cancel_job(job_id: str, label: str) -> None:
    """Cancela un Job evitando excepción si ya entró en estado terminal o CANCELLING."""
    try:
        st = _job_info(job_id)["status"]["state"]
        if st not in TERMINAL_STATES and st not in {"CANCELLING", "CANCELING"}:
            print(f"Cancelando Job {label}: {job_id}", flush=True)
            nebius_cli("ai", "job", "cancel", job_id, "--async")
    except (RuntimeError, OSError, json.JSONDecodeError, KeyError) as exc:
        try:
            st_after = _job_info(job_id)["status"]["state"]
        except (RuntimeError, OSError, json.JSONDecodeError, KeyError):
            print(f"Aviso cancelando {label} ({job_id}): {exc}", flush=True)
            return
        if st_after not in TERMINAL_STATES | {"CANCELLING", "CANCELING"}:
            print(f"Aviso cancelando {label} ({job_id}, estado={st_after}): {exc}", flush=True)


def _cancel_active_jobs(active_jobs: dict[str, str]) -> None:
    for label, job_id in active_jobs.items():
        _safe_cancel_job(job_id, label)


def _spent_gpu_usd_from_timings(
    timings: dict[str, dict[str, str]],
    spot_rate: float,
) -> float:
    total_s = 0.0
    for t in timings.values():
        created = datetime.fromisoformat(t["created"])
        finished = datetime.fromisoformat(t.get("finished") or t["observed"])
        total_s += max(0.0, (finished - created).total_seconds())
    return total_s / 3600.0 * spot_rate


def _first_created_dt(timings: dict[str, dict[str, str]]) -> datetime | None:
    if not timings:
        return None
    return min(datetime.fromisoformat(t["created"]) for t in timings.values())


def _drawn_ids_from_metrics(s3_client: Any, bucket: str, out_prefix: str) -> list[str]:
    raw = _read_s3_object(s3_client, bucket, f"{out_prefix}/metrics_batch.json")
    if raw is None:
        return []
    metrics = json.loads(raw)
    lat = metrics.get("steps", {}).get("illustration", {}).get("latency_s", {})
    return sorted(lat.keys())


def _is_transient_judge_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "429",
            "500",
            "502",
            "503",
            "504",
            "529",
            "rate",
            "unavailable",
            "timeout",
            "overloaded",
            "connection",
        )
    )


def build_gemma_user_messages(
    instructions: str,
    brief: str,
    image_b64: str,
) -> list[dict[str, Any]]:
    """Construye un único mensaje `user` compatible con la plantilla Jinja de Gemma 3."""
    return [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"{instructions}\n\n{brief}"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{image_b64}"},
                },
            ],
        }
    ]


async def _check_judge_access() -> None:
    from openai import AsyncOpenAI

    api_key = os.getenv("NEBIUS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Falta NEBIUS_API_KEY en .env")
    client = AsyncOpenAI(base_url="https://api.tokenfactory.nebius.com/v1/", api_key=api_key)
    models = await client.models.list()
    ids = {m.id for m in models.data}
    if JUDGE_MODEL not in ids:
        raise RuntimeError(f"El modelo juez {JUDGE_MODEL} no está disponible en tu cuenta.")


async def _review_all_pictures(
    *,
    ctx: dict[str, Any],
    run_dir: Path,
    orders_by_id: dict[str, dict[str, str]],
    picture_map: dict[str, dict[str, str]],
    concurrency: int = 4,
) -> tuple[int, int, float]:
    """Evalúa cada PNG con Gemma 3 vía un solo mensaje `user` (sin rol `system`)."""
    from openai import APIError, AsyncOpenAI

    api_key = os.getenv("NEBIUS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Falta NEBIUS_API_KEY para el juez visual.")
    client = AsyncOpenAI(base_url="https://api.tokenfactory.nebius.com/v1/", api_key=api_key)
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "review", "schema": Review.model_json_schema()},
    }
    reviews_dir = run_dir / "reviews"
    reviews_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(concurrency)
    total_to_review = len(picture_map)
    progress = {"done": 0}

    async def review_one(order_id: str, meta: dict[str, str]) -> dict[str, Any]:
        brief = make_order_brief(orders_by_id[order_id])
        identity = hashlib.sha256(
            (meta["sha256"] + brief + JUDGE_MODEL + JUDGE_INSTRUCTIONS).encode("utf-8")
        ).hexdigest()
        cache_file = reviews_dir / f"{order_id}_{identity[:12]}.json"
        prev_in = 0
        prev_out = 0
        if cache_file.exists():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("verdict") != "JUDGE_ERROR":
                progress["done"] += 1
                if progress["done"] % 20 == 0 or progress["done"] == total_to_review:
                    print(f"[juez] {progress['done']}/{total_to_review} revisadas", flush=True)
                return cached
            prev_in = int(cached.get("tokens_in", 0))
            prev_out = int(cached.get("tokens_out", 0))

        async with sem:
            data = _read_s3_object(ctx["s3"], ctx["bucket"], meta["key"])
            if data is None:
                return {
                    "id": order_id,
                    "verdict": "MISSING",
                    "tokens_in": prev_in,
                    "tokens_out": prev_out,
                }
            image_b64 = base64.b64encode(data).decode("ascii")
            messages = build_gemma_user_messages(JUDGE_INSTRUCTIONS, brief, image_b64)
            total_in = prev_in
            total_out = prev_out
            payload: dict[str, Any] = {}
            parse_retries = 0
            for attempt in range(3):
                try:
                    resp = await client.chat.completions.create(
                        model=JUDGE_MODEL,
                        messages=messages,
                        temperature=0,
                        response_format=response_format,
                    )
                    if resp.usage is not None:
                        total_in += int(resp.usage.prompt_tokens or 0)
                        total_out += int(resp.usage.completion_tokens or 0)
                    raw_content = resp.choices[0].message.content or ""
                    parsed = Review.model_validate_json(raw_content)
                    payload = {
                        "id": order_id,
                        "verdict": parsed.verdict,
                        "problems": parsed.problems,
                        "fix": parsed.fix,
                        "sha256": meta["sha256"],
                        "tokens_in": total_in,
                        "tokens_out": total_out,
                    }
                    break
                except (ValidationError, json.JSONDecodeError) as exc:
                    if parse_retries < 1 and attempt < 2:
                        parse_retries += 1
                        continue
                    payload = {
                        "id": order_id,
                        "verdict": "UNPARSEABLE",
                        "problems": [str(exc)],
                        "fix": "",
                        "sha256": meta["sha256"],
                        "tokens_in": total_in,
                        "tokens_out": total_out,
                    }
                    break
                except (APIError, OSError, RuntimeError, TimeoutError, ValueError) as exc:
                    if attempt < 2 and _is_transient_judge_error(exc):
                        await asyncio.sleep(2 * (attempt + 1))
                        continue
                    # No se cachea como veredicto válido: se reintentará al relanzar.
                    payload = {
                        "id": order_id,
                        "verdict": "JUDGE_ERROR",
                        "problems": [f"judge_error: {exc}"],
                        "fix": "",
                        "sha256": meta["sha256"],
                        "tokens_in": total_in,
                        "tokens_out": total_out,
                    }
                    break
            _atomic_write_json(cache_file, payload)

        progress["done"] += 1
        if progress["done"] % 20 == 0 or progress["done"] == total_to_review:
            print(f"[juez] {progress['done']}/{total_to_review} revisadas", flush=True)
        return payload

    results = await asyncio.gather(
        *(review_one(oid, meta) for oid, meta in sorted(picture_map.items()))
    )
    accepted = 0
    reviewed = 0
    tokens_in = 0
    tokens_out = 0
    for item in results:
        if item["verdict"] in ("PASS", "RETRY", "UNPARSEABLE"):
            reviewed += 1
        if item["verdict"] == "PASS":
            accepted += 1
        tokens_in += int(item.get("tokens_in", 0))
        tokens_out += int(item.get("tokens_out", 0))

    judge_cost = (
        tokens_in * JUDGE_INPUT_USD_PER_M + tokens_out * JUDGE_OUTPUT_USD_PER_M
    ) / 1_000_000
    _atomic_write_json(
        run_dir / "reviews_summary.json",
        {
            "judge_model": JUDGE_MODEL,
            "reviewed": reviewed,
            "accepted": accepted,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "judge_cost_usd": round(judge_cost, 6),
            "results": results,
        },
    )
    return reviewed, accepted, judge_cost


def _recover_missing_in_shard(
    *,
    ctx: dict[str, Any],
    run_dir: Path,
    run_id: str,
    base_prefix: str,
    label: str,
    expected_orders: list[dict[str, str]],
    prefixes: list[str],
    all_jobs: dict[str, str],
    all_prefixes: dict[str, str],
    all_timings: dict[str, dict[str, str]],
    active_jobs: dict[str, str],
    total_orders: int,
    spot_rate: float,
    budget_usd: float,
    deadline_minutes: float,
) -> tuple[list[str], str | None]:
    """Reintenta hasta MAX_SHARD_RETRIES veces solo las órdenes faltantes de un shard."""
    used_prefixes = list(prefixes)
    for retry_idx in range(1, MAX_SHARD_RETRIES + 1):
        completed_ids: set[str] = set()
        for pref in used_prefixes:
            completed_ids.update(_snapshot_complete_pngs(ctx["s3"], ctx["bucket"], pref).keys())
        rem = missing_orders(expected_orders, completed_ids)
        if not rem:
            return used_prefixes, None
        spent_gpu = _spent_gpu_usd_from_timings(all_timings, spot_rate)
        if should_stop_for_deadline(
            _first_created_dt(all_timings), datetime.now(UTC), deadline_minutes
        ):
            return used_prefixes, "stopped_deadline"
        if should_stop_before_next_wave(
            spent_gpu_usd=spent_gpu,
            next_wave_jobs=1,
            spot_rate=spot_rate,
            num_orders=total_orders,
            budget_usd=budget_usd,
        ):
            return used_prefixes, "stopped_budget_limit"

        retry_label = f"{label}-retry{retry_idx}"
        print(
            f"[{label}] Faltan {len(rem)} órdenes tras corte/error; lanzando {retry_label}...",
            flush=True,
        )
        shard_path = run_dir / "shards" / f"{retry_label}.csv"
        write_orders_csv(shard_path, rem)
        retry_prefix = f"{base_prefix}/{retry_label}"
        r_args = build_job_create_args(
            project_id=ctx["project_id"],
            job_name=f"{run_id}-{retry_label}",
            shard_path=shard_path,
            num_orders=len(rem),
            bucket_id=ctx["bucket_id"],
            region=ctx["region"],
            out_prefix=retry_prefix,
            subnet_id=ctx["subnet_id"],
        )
        r_job_id = _submit_once(r_args, run_dir / "receipts" / f"{retry_label}.json")
        all_jobs[retry_label] = r_job_id
        all_prefixes[retry_label] = retry_prefix
        active_jobs[retry_label] = r_job_id
        _, r_timings = _wait_for_jobs({retry_label: r_job_id}, run_dir, poll_s=15)
        all_timings.update(r_timings)
        active_jobs.pop(retry_label, None)
        used_prefixes.append(retry_prefix)
    return used_prefixes, None


def cmd_check() -> None:
    orders = load_orders(ORDERS_CSV)
    print(f"Órdenes cargadas: {len(orders)} ({ORDERS_CSV.name})")
    ctx = get_cloud_context()
    print(f"Perfil Nebius: {ctx['profile']} | Región: {ctx['region']}")
    print("Acceso S3 verificado (bucket oculto en salida estándar).")

    endpoints = json.loads(nebius_cli("ai", "endpoint", "list", "--format", "json")).get(
        "items", []
    )
    running_eps = [
        e["metadata"]["name"]
        for e in endpoints
        if e.get("status", {}).get("state") == "RUNNING"
    ]
    jobs = json.loads(nebius_cli("ai", "job", "list", "--format", "json")).get("items", [])
    active_jobs = [
        j["metadata"]["name"]
        for j in jobs
        if j.get("status", {}).get("state") not in TERMINAL_STATES
    ]
    print(f"Endpoints RUNNING: {len(running_eps)} | Jobs activos: {len(active_jobs)}")

    asyncio.run(_check_judge_access())
    print(f"Juez Token Factory verificado: {JUDGE_MODEL}")

    est_usd = check_budget_admission(
        estimated_gpu_hours=9 * EST_JOB_MINUTES / 60,
        spot_rate=DEFAULT_SPOT_RATE_USD_H,
        num_orders=len(orders),
        budget_usd=DEFAULT_BUDGET_USD,
    )
    print(
        f"Estimación previa HW3 (9 Jobs Spot H100 + 200 reviews): ~${est_usd:.2f} "
        f"<= ${DEFAULT_BUDGET_USD:.2f}"
    )
    print("CHECK_OK ($0 GPU)")


def cmd_dry_run(run_id: str) -> None:
    orders = load_orders(ORDERS_CSV)
    shards = split_into_shards(orders, shard_size=25)
    ctx = get_cloud_context()
    run_dir = RUNS_ROOT / run_id
    shard_path = run_dir / "shards" / "group-01.csv"
    write_orders_csv(shard_path, shards[0])
    args = build_job_create_args(
        project_id=ctx["project_id"],
        job_name=f"{run_id}-group-01",
        shard_path=shard_path,
        num_orders=len(shards[0]),
        bucket_id=ctx["bucket_id"],
        region=ctx["region"],
        out_prefix=f"runs/03-batch-media-generation-at-scale/{run_id}/group-01",
        subnet_id=ctx["subnet_id"],
    )
    nebius_cli(*args, "--dry-run")
    print(f"DRY_RUN_OK: {len(shards)} shards de 25 órdenes validados para run_id={run_id} ($0 GPU).")


def cmd_run(args_ns: argparse.Namespace) -> None:
    run_id = args_ns.run_id
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,35}[a-z0-9]", run_id):
        raise SystemExit("Usa un run_id en minúsculas, dígitos y guiones (3–37 chars).")

    orders = load_orders(ORDERS_CSV)
    orders_by_id = {o["id"]: o for o in orders}
    shards = split_into_shards(orders, shard_size=25)
    est_gpu_hours = (len(shards) + 1) * EST_JOB_MINUTES / 60
    est_total = check_budget_admission(
        estimated_gpu_hours=est_gpu_hours,
        spot_rate=args_ns.spot_rate,
        num_orders=len(orders),
        budget_usd=args_ns.budget_usd,
    )
    print(f"Admisión de presupuesto OK: ~${est_total:.2f} <= ${args_ns.budget_usd:.2f}", flush=True)

    ctx = get_cloud_context()
    run_dir = RUNS_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    base_prefix = f"runs/03-batch-media-generation-at-scale/{run_id}"

    all_jobs: dict[str, str] = {}
    all_prefixes: dict[str, str] = {}
    all_timings: dict[str, dict[str, str]] = {}
    active_jobs: dict[str, str] = {}
    peak_parallel = 1
    stopped_reason: str | None = None
    completed_before_ids: list[str] = []
    generated_on_resume_ids: list[str] = []
    no_interruption_warning = False

    try:
        # --- Grupo 1: ejecución + interrupción rápida sin carrera + resume ---
        g1_path = run_dir / "shards" / "group-01.csv"
        write_orders_csv(g1_path, shards[0])
        g1_prefix = f"{base_prefix}/group-01"
        g1_args = build_job_create_args(
            project_id=ctx["project_id"],
            job_name=f"{run_id}-group-01",
            shard_path=g1_path,
            num_orders=len(shards[0]),
            bucket_id=ctx["bucket_id"],
            region=ctx["region"],
            out_prefix=g1_prefix,
            subnet_id=ctx["subnet_id"],
        )
        g1_job_id = _submit_once(g1_args, run_dir / "receipts" / "group-01.json")
        all_jobs["group-01"] = g1_job_id
        all_prefixes["group-01"] = g1_prefix
        active_jobs["group-01"] = g1_job_id
        print(f"Grupo 1 enviado: {g1_job_id}", flush=True)

        before_path = run_dir / "before-resume.json"
        if not before_path.exists():
            # Sondeo rápido por claves S3 (0.5 s cuando RUNNING) reduciendo llamadas al CLI.
            last_reported = None
            st = "PROVISIONING"
            poll_count = 0
            while True:
                if poll_count % 5 == 0:
                    st = _job_info(g1_job_id)["status"]["state"]
                poll_count += 1
                keys = _list_picture_keys(ctx["s3"], ctx["bucket"], f"{g1_prefix}/cards/")
                status_tuple = (st, len(keys))
                if status_tuple != last_reported:
                    print(f"[group-01] estado={st} | claves PNG={len(keys)}", flush=True)
                    last_reported = status_tuple
                if len(keys) >= args_ns.interrupt_after:
                    _safe_cancel_job(g1_job_id, "group-01")
                    break
                if st in TERMINAL_STATES:
                    break
                time.sleep(0.5 if st == "RUNNING" else 5.0)
            _, g1_timings = _wait_for_jobs({"group-01": g1_job_id}, run_dir, poll_s=5)
            all_timings.update(g1_timings)
            active_jobs.pop("group-01", None)
            before_snap = _snapshot_complete_pngs(ctx["s3"], ctx["bucket"], g1_prefix)
            if not before_snap:
                raise RuntimeError(
                    "group-01 terminó con 0 PNGs íntegras antes del corte; "
                    "no se guardó before-resume.json para evitar un falso resume."
                )
            _atomic_write_json(before_path, before_snap)
        else:
            all_timings["group-01"] = _record_job_timing(run_dir, "group-01", g1_job_id)
            active_jobs.pop("group-01", None)
            before_snap = json.loads(before_path.read_text(encoding="utf-8"))

        completed_before_ids = sorted(before_snap.keys())
        rem_orders = missing_orders(shards[0], set(completed_before_ids))
        print(
            f"Corte verificado: {len(completed_before_ids)} PNGs íntegras antes del corte; "
            f"{len(rem_orders)} pendientes para resume.",
            flush=True,
        )

        if rem_orders:
            g1r_path = run_dir / "shards" / "group-01-resume.csv"
            write_orders_csv(g1r_path, rem_orders)
            g1r_prefix = f"{base_prefix}/group-01-resume"
            g1r_args = build_job_create_args(
                project_id=ctx["project_id"],
                job_name=f"{run_id}-group-01-resume",
                shard_path=g1r_path,
                num_orders=len(rem_orders),
                bucket_id=ctx["bucket_id"],
                region=ctx["region"],
                out_prefix=g1r_prefix,
                subnet_id=ctx["subnet_id"],
            )
            g1r_job_id = _submit_once(g1r_args, run_dir / "receipts" / "group-01-resume.json")
            all_jobs["group-01-resume"] = g1r_job_id
            all_prefixes["group-01-resume"] = g1r_prefix
            active_jobs["group-01-resume"] = g1r_job_id
            _, g1r_timings = _wait_for_jobs({"group-01-resume": g1r_job_id}, run_dir, poll_s=15)
            all_timings.update(g1r_timings)
            active_jobs.pop("group-01-resume", None)

            resume_prefixes, stopped_reason = _recover_missing_in_shard(
                ctx=ctx,
                run_dir=run_dir,
                run_id=run_id,
                base_prefix=base_prefix,
                label="group-01-resume",
                expected_orders=rem_orders,
                prefixes=[g1r_prefix],
                all_jobs=all_jobs,
                all_prefixes=all_prefixes,
                all_timings=all_timings,
                active_jobs=active_jobs,
                total_orders=len(orders),
                spot_rate=args_ns.spot_rate,
                budget_usd=args_ns.budget_usd,
                deadline_minutes=args_ns.deadline_minutes,
            )
            drawn_union: set[str] = set()
            for rpref in resume_prefixes:
                drawn_union.update(_drawn_ids_from_metrics(ctx["s3"], ctx["bucket"], rpref))
                drawn_union.update(_snapshot_complete_pngs(ctx["s3"], ctx["bucket"], rpref).keys())
            generated_on_resume_ids = sorted(drawn_union)

            after_before_snap = _snapshot_complete_pngs(ctx["s3"], ctx["bucket"], g1_prefix)
            verify_fingerprints_unchanged(before_snap, after_before_snap)
            print("Huellas SHA-256 originales verificadas sin cambios.", flush=True)
        else:
            if not args_ns.allow_no_interruption:
                raise RuntimeError(
                    "group-01 completó las 25 órdenes antes de cancelarse (sin prueba de resume). "
                    "Abortado antes de lanzar group-02..08; usa --allow-no-interruption si deseas seguir."
                )
            no_interruption_warning = True

        # --- Grupos 2..8 con control de presupuesto, deadline y recuperación Spot ---
        remaining_shards = list(enumerate(shards[1:], start=2))
        parallel = max(1, int(args_ns.parallel))
        for i in range(0, len(remaining_shards), parallel):
            if stopped_reason:
                break
            wave = remaining_shards[i : i + parallel]
            spent_gpu = _spent_gpu_usd_from_timings(all_timings, args_ns.spot_rate)
            if should_stop_for_deadline(
                _first_created_dt(all_timings), datetime.now(UTC), args_ns.deadline_minutes
            ):
                stopped_reason = "stopped_deadline"
                print(
                    f"Parada por deadline ({args_ns.deadline_minutes:.0f} min) "
                    f"antes de ola {[idx for idx, _ in wave]}.",
                    flush=True,
                )
                break
            if should_stop_before_next_wave(
                spent_gpu_usd=spent_gpu,
                next_wave_jobs=len(wave),
                spot_rate=args_ns.spot_rate,
                num_orders=len(orders),
                budget_usd=args_ns.budget_usd,
            ):
                stopped_reason = "stopped_budget_limit"
                print(
                    f"Parada preventiva de presupuesto antes de ola {[idx for idx, _ in wave]} "
                    f"(gastado GPU ~${spent_gpu:.4f}).",
                    flush=True,
                )
                break

            wave_jobs: dict[str, str] = {}
            wave_meta: list[tuple[str, list[dict[str, str]], str]] = []
            for idx, shard in wave:
                label = f"group-{idx:02d}"
                shard_path = run_dir / "shards" / f"{label}.csv"
                write_orders_csv(shard_path, shard)
                prefix = f"{base_prefix}/{label}"
                j_args = build_job_create_args(
                    project_id=ctx["project_id"],
                    job_name=f"{run_id}-{label}",
                    shard_path=shard_path,
                    num_orders=len(shard),
                    bucket_id=ctx["bucket_id"],
                    region=ctx["region"],
                    out_prefix=prefix,
                    subnet_id=ctx["subnet_id"],
                )
                jid = _submit_once(j_args, run_dir / "receipts" / f"{label}.json")
                wave_jobs[label] = jid
                all_jobs[label] = jid
                all_prefixes[label] = prefix
                active_jobs[label] = jid
                wave_meta.append((label, shard, prefix))
            peak_parallel = max(peak_parallel, len(wave_jobs))
            _, wave_timings = _wait_for_jobs(wave_jobs, run_dir, poll_s=15)
            all_timings.update(wave_timings)
            for label in wave_jobs:
                active_jobs.pop(label, None)

            for label, shard, prefix in wave_meta:
                _, stopped_reason = _recover_missing_in_shard(
                    ctx=ctx,
                    run_dir=run_dir,
                    run_id=run_id,
                    base_prefix=base_prefix,
                    label=label,
                    expected_orders=shard,
                    prefixes=[prefix],
                    all_jobs=all_jobs,
                    all_prefixes=all_prefixes,
                    all_timings=all_timings,
                    active_jobs=active_jobs,
                    total_orders=len(orders),
                    spot_rate=args_ns.spot_rate,
                    budget_usd=args_ns.budget_usd,
                    deadline_minutes=args_ns.deadline_minutes,
                )
                if stopped_reason:
                    break
    finally:
        if active_jobs:
            _cancel_active_jobs(active_jobs)

    # --- Consolidación de PNGs completas, juez y métricas finales ---
    gpu_cost_usd = _spent_gpu_usd_from_timings(all_timings, args_ns.spot_rate)
    jobs_wall_min = compute_wall_minutes(all_timings, datetime.now(UTC))

    picture_map: dict[str, dict[str, str]] = {}
    for prefix in all_prefixes.values():
        picture_map.update(_snapshot_complete_pngs(ctx["s3"], ctx["bucket"], prefix))

    reviewed = 0
    accepted = 0
    judge_cost_usd = 0.0
    if not args_ns.skip_judge and picture_map:
        reviewed, accepted, judge_cost_usd = asyncio.run(
            _review_all_pictures(
                ctx=ctx,
                run_dir=run_dir,
                orders_by_id=orders_by_id,
                picture_map=picture_map,
            )
        )

    run_finished_path = run_dir / "run_finished_at.txt"
    if not run_finished_path.exists():
        run_finished_at = datetime.now(UTC)
        run_finished_path.write_text(run_finished_at.isoformat() + "\n", encoding="utf-8")
    else:
        run_finished_at = datetime.fromisoformat(run_finished_path.read_text(encoding="utf-8").strip())
    wall_min = compute_wall_minutes(all_timings, run_finished_at, run_end=run_finished_at)

    if stopped_reason:
        outcome = stopped_reason
    elif no_interruption_warning:
        outcome = "warning_no_interruption_resume"
    elif len(picture_map) < len(orders):
        outcome = f"incomplete ({len(picture_map)}/{len(orders)})"
    elif reviewed and (accepted / reviewed) < args_ns.min_acceptance:
        outcome = (
            f"completed_below_min_acceptance ({accepted}/{reviewed} = "
            f"{accepted/reviewed:.1%} < {args_ns.min_acceptance:.0%})"
        )
    else:
        outcome = "completed"

    summary = compute_hw3_summary(
        records=len(orders),
        completed_records=len(picture_map),
        outcome=outcome,
        job_ids=list(all_jobs.values()),
        peak_parallel_jobs=peak_parallel,
        actual_wall_min=wall_min,
        gpu_cost_usd=gpu_cost_usd,
        judge_cost_usd=judge_cost_usd,
        accepted_illustrations=accepted,
        reviewed_illustrations=reviewed,
        completed_before_interruption=completed_before_ids,
        generated_on_resume=generated_on_resume_ids,
    )
    _atomic_write_json(SUMMARY_PATH, summary)
    _atomic_write_json(run_dir / "summary.json", summary)
    _atomic_write_json(
        run_dir / "report_detailed.json",
        {
            "run_id": run_id,
            "summary": summary,
            "jobs_wall_min": round(jobs_wall_min, 2),
            "spot_rate_usd_h": args_ns.spot_rate,
            "budget_usd": args_ns.budget_usd,
            "deadline_minutes": args_ns.deadline_minutes,
            "min_acceptance": args_ns.min_acceptance,
            "gpu_cost_usd": round(gpu_cost_usd, 6),
            "judge_cost_usd": round(judge_cost_usd, 6),
            "timings": all_timings,
            "prefixes": all_prefixes,
            "non_completed_jobs": {
                lbl: t["state"] for lbl, t in all_timings.items() if t["state"] != "COMPLETED"
            },
        },
    )
    print("\n=== SUMMARY.JSON ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


def cmd_judge(args_ns: argparse.Namespace) -> None:
    """Re-ejecuta solo el juez visual sobre las PNGs ya guardadas en S3 ($0 GPU)."""
    run_id = args_ns.run_id
    run_dir = RUNS_ROOT / run_id
    detail_path = run_dir / "report_detailed.json"
    if not detail_path.is_file():
        raise SystemExit(f"No existe {detail_path}; ejecuta primero `run`.")

    detail = json.loads(detail_path.read_text(encoding="utf-8"))
    prev_summary = detail["summary"]
    all_timings = detail["timings"]
    all_prefixes = detail.get("prefixes") or {
        lbl: f"runs/03-batch-media-generation-at-scale/{run_id}/{lbl}" for lbl in all_timings
    }

    orders = load_orders(ORDERS_CSV)
    orders_by_id = {o["id"]: o for o in orders}
    ctx = get_cloud_context()

    picture_map: dict[str, dict[str, str]] = {}
    for prefix in all_prefixes.values():
        picture_map.update(_snapshot_complete_pngs(ctx["s3"], ctx["bucket"], prefix))
    print(f"PNGs íntegras encontradas en S3: {len(picture_map)}/{len(orders)}", flush=True)

    reviewed, accepted, judge_cost_usd = asyncio.run(
        _review_all_pictures(
            ctx=ctx,
            run_dir=run_dir,
            orders_by_id=orders_by_id,
            picture_map=picture_map,
        )
    )

    gpu_cost_usd = _spent_gpu_usd_from_timings(all_timings, args_ns.spot_rate)
    run_finished_at = datetime.now(UTC)
    (run_dir / "run_finished_at.txt").write_text(
        run_finished_at.isoformat() + "\n", encoding="utf-8"
    )
    jobs_wall_min = compute_wall_minutes(all_timings, run_finished_at)
    wall_min = compute_wall_minutes(all_timings, run_finished_at, run_end=run_finished_at)

    if len(picture_map) < len(orders):
        outcome = f"incomplete ({len(picture_map)}/{len(orders)})"
    elif reviewed == 0:
        outcome = "judge_failed_no_reviews"
    elif reviewed < len(picture_map):
        outcome = f"completed_partial_reviews ({reviewed}/{len(picture_map)})"
    elif (accepted / reviewed) < args_ns.min_acceptance:
        outcome = (
            f"completed_below_min_acceptance ({accepted}/{reviewed} = "
            f"{accepted/reviewed:.1%} < {args_ns.min_acceptance:.0%})"
        )
    else:
        outcome = "completed"

    summary = compute_hw3_summary(
        records=len(orders),
        completed_records=len(picture_map),
        outcome=outcome,
        job_ids=prev_summary["job_ids"],
        peak_parallel_jobs=prev_summary["peak_parallel_jobs"],
        actual_wall_min=wall_min,
        gpu_cost_usd=gpu_cost_usd,
        judge_cost_usd=judge_cost_usd,
        accepted_illustrations=accepted,
        reviewed_illustrations=reviewed,
        completed_before_interruption=prev_summary["completed_before_interruption"],
        generated_on_resume=prev_summary["generated_on_resume"],
    )
    _atomic_write_json(SUMMARY_PATH, summary)
    _atomic_write_json(run_dir / "summary.json", summary)
    _atomic_write_json(
        detail_path,
        {
            **detail,
            "summary": summary,
            "jobs_wall_min": round(jobs_wall_min, 2),
            "spot_rate_usd_h": args_ns.spot_rate,
            "min_acceptance": args_ns.min_acceptance,
            "gpu_cost_usd": round(gpu_cost_usd, 6),
            "judge_cost_usd": round(judge_cost_usd, 6),
            "prefixes": all_prefixes,
        },
    )
    print("\n=== SUMMARY.JSON ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Controlador modular de Homework 3 (Batch Spot).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="Verifica CLI, bucket S3, recursos vivos y juez ($0 GPU).")
    p_dry = sub.add_parser("dry-run", help="Valida el comando nebius ai job create ($0 GPU).")
    p_dry.add_argument("--run-id", default="hw3-studio-01")

    p_run = sub.add_parser("run", help="Ejecuta los 8 shards, corte/resume y juez.")
    p_run.add_argument("--run-id", required=True)
    p_run.add_argument("--parallel", type=int, default=1)
    p_run.add_argument("--budget-usd", type=float, default=DEFAULT_BUDGET_USD)
    p_run.add_argument("--spot-rate", type=float, default=DEFAULT_SPOT_RATE_USD_H)
    p_run.add_argument("--deadline-minutes", type=float, default=DEFAULT_DEADLINE_MINUTES)
    p_run.add_argument("--min-acceptance", type=float, default=0.40)
    p_run.add_argument("--interrupt-after", type=int, default=DEFAULT_INTERRUPT_AFTER)
    p_run.add_argument("--allow-no-interruption", action="store_true")
    p_run.add_argument("--skip-judge", action="store_true")

    p_judge = sub.add_parser("judge", help="Re-ejecuta el juez visual sobre S3 ($0 GPU).")
    p_judge.add_argument("--run-id", required=True)
    p_judge.add_argument("--spot-rate", type=float, default=DEFAULT_SPOT_RATE_USD_H)
    p_judge.add_argument("--min-acceptance", type=float, default=0.40)
    return parser.parse_args()


if __name__ == "__main__":
    ns = parse_args()
    if ns.cmd == "check":
        cmd_check()
    elif ns.cmd == "dry-run":
        cmd_dry_run(ns.run_id)
    elif ns.cmd == "run":
        cmd_run(ns)
    elif ns.cmd == "judge":
        cmd_judge(ns)
