"""Runner reproducible para Q1, Q2 y Q3 de Homework 2 (basado en 03-gpu-tools.ipynb).

Ejecuta sobre Nebius Serverless AI (`H100` `spot` en `eu-north1`):
- Q1: Media agent controlando un Endpoint de Sana (start -> generate -> stop).
- Q2 & Q3: Job agent con `job_instructions` modificado pidiendo 6 prompts (cuando
  MAX_OPTIONS=4 provoca ModelRetry) + Job real de 4 opciones en H100 Spot y cálculo
  de coste por imagen.

Garantiza limpieza total (`delete_agent_endpoints()` y `delete_unfinished_jobs()`)
en `finally` incluso ante cualquier error.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Literal

import dotenv
import nebius.aio.channel as _nebius_channel
import nebius.base.tls_certificates as _nebius_tls
import nebius_serverless as ns
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.messages import FunctionToolCallEvent

# En entornos con proxy TLS (Antigravity), el SDK de Nebius ignora SSL_CERT_FILE
# en get_system_certificates(); respetamos la variable de entorno sin tocar site-packages.
_env_ca = os.getenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH") or os.getenv("SSL_CERT_FILE")
if _env_ca and Path(_env_ca).is_file():
    _nebius_tls.get_system_certificates = lambda: _env_ca
    _nebius_channel.get_system_certificates = lambda: _env_ca

CODE = Path(__file__).resolve().parent
sys.path.insert(0, str(CODE))
dotenv.load_dotenv(CODE / ".env", override=True)

from agent_utils import lesson_model  # noqa: E402
from gen import ImageGenerator  # noqa: E402
from gpu_utils import delete_agent_endpoints, delete_unfinished_jobs, s3  # noqa: E402

SANA_MODEL = "Efficient-Large-Model/Sana_1600M_1024px_diffusers"
WORKER_IMAGE = "docker.io/mnrozhkov/santa-worker:v0.1.0"
KEYFRAME_SIZE = (832, 480)
MAX_OPTIONS = 4
H100_SPOT_USD_H = 2.07
FINAL = {"COMPLETED", "FAILED", "ERROR", "CANCELLED"}

IDEA = (
    "Leo's birthday card. Leo, 9, wished for a red bicycle. Show the bicycle with a big bow "
    "on its handlebars, on a green lawn on a sunny morning, with balloons tied to a fence "
    "behind it, in a whimsical children's-book style. "
    "No people, no faces, no text, no logos."
)


class CountingCallback:
    """Imprime cada TOOL CALL igual que NamedCallback y cuenta el total."""

    def __init__(self, agent_name: str):
        self.agent_name = agent_name
        self.calls: list[dict[str, object]] = []

    async def print_function_calls(self, ctx, event):
        if hasattr(event, "__aiter__"):
            async for sub in event:
                await self.print_function_calls(ctx, sub)
            return

        if isinstance(event, FunctionToolCallEvent):
            tool_name = event.part.tool_name
            args = event.part.args
            self.calls.append({"tool": tool_name, "args": str(args)})
            print(f"TOOL CALL ({self.agent_name}): {tool_name}({args})", flush=True)

    async def __call__(self, ctx, event):
        return await self.print_function_calls(ctx, event)


def preempted(job) -> bool:
    details = job.record["status"].get("state_details") or {}
    return job.status == "ERROR" and details.get("code") == "Preempted"


def cancel_job(job) -> bool:
    job.get(quiet=True)
    if job.status in FINAL:
        return False
    job.cancel()
    return True


async def run_all() -> dict[str, object]:
    api_key = os.getenv("NEBIUS_API_KEY", "").strip()
    bucket = os.getenv("BUCKET", "").strip()
    if not api_key:
        raise SystemExit("Falta NEBIUS_API_KEY en 02-media-agent/.env")
    if not bucket:
        raise SystemExit("Falta BUCKET en 02-media-agent/.env")

    model = lesson_model()

    # --- Estado compartido Sección 1 (Endpoint) ---
    endpoints: dict[str, ns.Endpoint] = {}
    running_since: dict[str, float] = {}
    images: list[tuple[str, str]] = []

    def start_endpoint(model_name: Literal["sana"]) -> str:
        """
        Start a GPU endpoint for the model and wait until it's ready.
        sana generates images. It takes several minutes. A running endpoint is reused.
        """
        endpoint = endpoints.get(model_name)
        if endpoint is None:
            name = f"agent-sana-{datetime.now():%Y%m%d-%H%M%S}"
            endpoint = ns.Endpoint(
                name=name,
                image="cr.eu-north1.nebius.cloud/e00gw2b7v3pxetvpy7/sana-serve:d315ae1",
                port=8000,
                gpu="h100",
                pricing="spot",
                disk="500Gi",
                shm="16Gi",
            ).create()
            endpoints[model_name] = endpoint
            running_since[model_name] = time.monotonic()
            print(f"Created {name}: {endpoint.id}", flush=True)
        elif model_name not in running_since:
            endpoint.start()
            running_since[model_name] = time.monotonic()

        endpoint.wait("30m", probe="/v1/models")
        if endpoint.status != "RUNNING":
            raise RuntimeError(f"The {model_name} endpoint is {endpoint.status}: check its logs")
        return f"The {model_name} endpoint is ready"

    def stop_endpoint(model_name: Literal["sana"]) -> str:
        """
        Stop the GPU endpoint for the model. Call it as soon as you don't need that model.
        start_endpoint starts it again.
        """
        if model_name not in running_since:
            return f"The {model_name} endpoint isn't running"
        endpoints[model_name].stop()
        endpoints[model_name].wait("10m", until="stopped")
        running_since.pop(model_name, None)
        return f"The {model_name} endpoint is stopped"

    def stop_endpoints() -> None:
        for m in list(running_since):
            stop_endpoint(m)

    def running_endpoint(model_name: str) -> ns.Endpoint:
        if model_name not in running_since:
            raise ModelRetry(
                f"The {model_name} endpoint isn't running. Call start_endpoint('{model_name}') first."
            )
        return endpoints[model_name]

    def generate_image(prompt: str) -> str:
        """
        Generate an image with the sana endpoint, save it and return the path.
        """
        endpoint = running_endpoint("sana")
        generator = ImageGenerator(endpoint.url, SANA_MODEL, token=endpoint.token, size="832x480")
        path = generator.generate_image_tool(prompt)
        images.append((path, prompt))
        return path

    # --- Estado compartido Sección 2 (Job) ---
    jobs: list[ns.Job] = []
    options: list[tuple[str, str]] = []
    job_runs: list[dict[str, object]] = []

    def generate_keyframe_options(prompts: list[str]) -> list[str]:
        """
        Generate one image per prompt with sana, all in one GPU Job, and return their paths.
        Send 2 to 4 different prompts for the same idea.
        The Job starts a GPU, loads the model once, makes the images and stops by itself.
        It takes several minutes.
        """
        if not 1 <= len(prompts) <= MAX_OPTIONS:
            raise ModelRetry(f"Send between 1 and {MAX_OPTIONS} prompts.")

        name = f"images-{datetime.now():%Y%m%d-%H%M%S}"
        local = CODE / "out" / "jobs" / name
        local.mkdir(parents=True, exist_ok=True)
        request = local / "request.json"
        width, height = KEYFRAME_SIZE
        request.write_text(
            json.dumps(
                {
                    "kind": "images",
                    "prompts": prompts,
                    "width": width,
                    "height": height,
                    "out": f"/data/jobs/{name}",
                }
            )
        )

        started = time.monotonic()
        for attempt in (1, 2):
            job = ns.Job(
                name=f"{name}-{attempt}",
                image=WORKER_IMAGE,
                command=["python", "/job/job_gen.py", "/job/request.json"],
                gpu="h100",
                pricing="spot",
                timeout="1h",
                disk="500Gi",
                volumes=[f"s3://{bucket}:/data"],
                inject_files=[
                    f"{CODE / 'job_gen.py'}:/job/job_gen.py",
                    f"{request.resolve()}:/job/request.json",
                ],
            ).create()
            jobs.append(job)
            job.wait()
            if not preempted(job):
                break
            print(f"Job {job.id} was preempted: creating it once more", flush=True)
        seconds = time.monotonic() - started
        if job.status != "COMPLETED":
            raise RuntimeError(f"Job {job.id} ended {job.status}: see nebius ai job logs {job.id}")

        files = [f"image-{i}.png" for i in range(len(prompts))]
        for f in [*files, "metrics.json"]:
            s3("cp", f"s3://{bucket}/jobs/{name}/{f}", str(local / f))
        metrics = json.loads((local / "metrics.json").read_text())
        paths = [str(local / f) for f in files]
        options.extend(zip(paths, prompts, strict=True))

        job_cost = seconds / 3600 * H100_SPOT_USD_H
        cost_per_image = job_cost / len(paths)
        job_runs.append(
            {
                "job_name": name,
                "seconds": round(seconds, 2),
                "num_images": len(paths),
                "job_cost_usd": round(job_cost, 6),
                "cost_per_image_usd": round(cost_per_image, 6),
                "metrics": metrics,
            }
        )
        print(
            f"Job metrics -> seconds={seconds:.2f}, len(paths)={len(paths)}, "
            f"job_cost=${job_cost:.4f}, cost_per_image=${cost_per_image:.4f}",
            flush=True,
        )
        return paths

    media_instructions = """
You make the keyframe for an animated Christmas card, based on the idea the user gives you.

You run the image model on a GPU endpoint. It costs money while it runs.
Start the sana endpoint, generate the image and stop the endpoint
as soon as you have it.

Answer with the path of the keyframe.
""".strip()

    job_instructions = """
Write 6 different prompts for the idea and generate them with one call to
generate_keyframe_options. The call runs a GPU Job that takes several minutes
and costs money: call it only once.

Answer with the paths it returned.
""".strip()

    media_agent = Agent(
        name="media_agent",
        model=model,
        tools=[start_endpoint, stop_endpoint, generate_image],
        instructions=media_instructions,
    )
    job_agent = Agent(
        name="job_agent",
        model=model,
        tools=[generate_keyframe_options],
        output_type=list[str],
        instructions=job_instructions,
    )

    q1_cb = CountingCallback("media_agent")
    q2_cb = CountingCallback("job_agent")
    q1_output = ""
    q2_output: list[str] = []

    try:
        print("\n=== Q1: Tool calls with an Endpoint (Sana H100 Spot) ===", flush=True)
        q1_start = time.monotonic()
        try:
            res1 = await media_agent.run(IDEA, event_stream_handler=q1_cb)
            q1_output = str(res1.output)
        finally:
            stop_endpoints()
        q1_elapsed = time.monotonic() - q1_start
        print(f"Q1 terminado en {q1_elapsed:.1f} s | TOOL CALLS = {len(q1_cb.calls)}", flush=True)
        print(f"Q1 output: {q1_output}", flush=True)

        # Limpiar el Endpoint de Q1 antes de pasar a Q2
        delete_agent_endpoints()

        print("\n=== Q2 & Q3: Images and Cost from a Job (6 prompts -> MAX_OPTIONS=4) ===", flush=True)
        q2_start = time.monotonic()
        try:
            res2 = await job_agent.run(IDEA, event_stream_handler=q2_cb)
            q2_output = [Path(p).name for p in res2.output]
        finally:
            for j in jobs:
                cancel_job(j)
        q2_elapsed = time.monotonic() - q2_start
        print(
            f"Q2 terminado en {q2_elapsed:.1f} s | TOOL CALLS = {len(q2_cb.calls)} | len(options) = {len(options)}",
            flush=True,
        )
    finally:
        print("\n=== Clean up final (Endpoints y Jobs) ===", flush=True)
        try:
            stop_endpoints()
        except Exception as exc:
            print(f"Aviso en stop_endpoints: {exc}", flush=True)
        delete_agent_endpoints()
        delete_unfinished_jobs([j.id for j in jobs])

    summary = {
        "idea": IDEA,
        "q1_tool_calls_count": len(q1_cb.calls),
        "q1_tool_calls": [c["tool"] for c in q1_cb.calls],
        "q1_images_count": len(images),
        "q2_tool_calls_count": len(q2_cb.calls),
        "q2_tool_calls": [c["tool"] for c in q2_cb.calls],
        "q2_options_count": len(options),
        "q2_output_files": q2_output,
        "q3_job_runs": job_runs,
    }
    out_file = CODE / "hw2_q1_q2_q3_results.json"
    out_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nGuardado en: {out_file.name}", flush=True)
    return summary


if __name__ == "__main__":
    asyncio.run(run_all())
