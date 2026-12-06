"""Runner de Homework 1 (Módulo 1): 10 activos en 1 corrida + métricas de coste.

Genera 10 fotografías de producto estilo estudio para carruseles multimarca usando
un Endpoint compatible con OpenAI (/v1/images/generations) en Nebius Serverless AI,
registra startup/load/latencias y calcula las 7 respuestas del formulario oficial.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from dotenv import dotenv_values
from PIL import Image, ImageDraw

# Permite importar la calculadora hermana sin depender de la instalación como paquete.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cost_calculator import summarize_hw1_run  # noqa: E402

MODEL_ID = "Efficient-Large-Model/Sana_1600M_1024px_diffusers"
DEFAULT_SIZE = "512x512"
DEFAULT_STEPS = 20
DEFAULT_GUIDANCE = 4.5
DEFAULT_NEGATIVE_PROMPT = "blurry, deformed, text, watermark, signature, people, human, face"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

CREATIVE_IDEA_EN = (
    "I am building a multi-brand marketing media factory that turns structured product briefs "
    "into clean studio visuals for social media carousels and short video keyframes. "
    "I chose 10 everyday consumer product scenes without text or people so I can reuse the "
    "same asset set for layout composition and Homework 3 batch scaling."
)

HW1_PROMPTS: list[dict[str, object]] = [
    {
        "id": 1,
        "slug": "ceramic-mug",
        "title": "Taza cerámica artesanal",
        "seed": 101,
        "prompt": (
            "Editorial studio product photography of a matte terracotta ceramic coffee mug "
            "resting on a warm travertine stone plinth, soft morning window light, clean beige "
            "minimalist backdrop, sharp focus, 50mm lens, no people, no text"
        ),
    },
    {
        "id": 2,
        "slug": "running-sneaker",
        "title": "Zapatilla deportiva minimalista",
        "seed": 102,
        "prompt": (
            "Clean commercial studio photograph of a minimalist sage-green and cream running "
            "sneaker floating slightly above a brushed concrete block, crisp rim lighting, "
            "soft studio shadows, high detail, no people, no text"
        ),
    },
    {
        "id": 3,
        "slug": "desk-lamp",
        "title": "Lámpara de escritorio",
        "seed": 103,
        "prompt": (
            "Architectural studio photo of a modern matte black and brushed brass desk lamp "
            "casting a warm cone of light over a light oak surface, calm neutral background, "
            "editorial lighting, no people, no text"
        ),
    },
    {
        "id": 4,
        "slug": "urban-bicycle",
        "title": "Bicicleta urbana",
        "seed": 104,
        "prompt": (
            "Minimalist studio profile shot of a sleek cobalt-blue urban commuter bicycle "
            "against a smooth light-gray cyclorama wall, crisp shadows, industrial design "
            "showcase lighting, no people, no text"
        ),
    },
    {
        "id": 5,
        "slug": "waterproof-backpack",
        "title": "Mochila impermeable",
        "seed": 105,
        "prompt": (
            "Commercial studio photograph of an olive-green waterproof roll-top commuter "
            "backpack standing upright on a pale limestone pedestal, natural diffused daylight, "
            "clean textured backdrop, no people, no text"
        ),
    },
    {
        "id": 6,
        "slug": "hardcover-notebook",
        "title": "Cuaderno de tapa dura",
        "seed": 106,
        "prompt": (
            "Overhead flat-lay studio photo of a linen-bound mustard-yellow hardcover "
            "notebook beside a matte black fountain pen on warm sand-colored paper, soft "
            "directional shadows, no people, no text"
        ),
    },
    {
        "id": 7,
        "slug": "steel-thermos",
        "title": "Termo de acero inoxidable",
        "seed": 107,
        "prompt": (
            "Minimalist studio product shot of a brushed stainless steel insulated bottle "
            "with subtle condensation droplets on dark slate stone, dramatic softbox lighting, "
            "crisp reflections, no people, no text"
        ),
    },
    {
        "id": 8,
        "slug": "acetate-sunglasses",
        "title": "Gafas de sol de acetato",
        "seed": 108,
        "prompt": (
            "Editorial luxury product photography of tortoiseshell acetate sunglasses resting "
            "on a sculpted travertine arch with warm golden hour shadows across a cream "
            "plaster wall, no people, no text"
        ),
    },
    {
        "id": 9,
        "slug": "ceramic-planter",
        "title": "Maceta cerámica con planta",
        "seed": 109,
        "prompt": (
            "Warm minimalist interior studio shot of a speckled white ceramic planter holding "
            "a sculptural green monstera leaf on a natural oak bench, soft window light, "
            "no people, no text"
        ),
    },
    {
        "id": 10,
        "slug": "wireless-headphones",
        "title": "Auriculares inalámbricos",
        "seed": 110,
        "prompt": (
            "High-precision industrial design studio photo of matte graphite over-ear "
            "wireless headphones resting on a curved anodized aluminum stand, soft gradient "
            "background, studio key light, no people, no text"
        ),
    },
]

RequestFn = Callable[[str, str, str, dict | None, int], dict]
SleepFn = Callable[[float], None]


def _ssl_context() -> ssl.SSLContext:
    """Construye contexto TLS respetando SSL_CERT_FILE/REQUESTS_CA_BUNDLE del entorno."""
    env_ca = os.getenv("SSL_CERT_FILE") or os.getenv("REQUESTS_CA_BUNDLE")
    if env_ca and Path(env_ca).is_file():
        return ssl.create_default_context(cafile=env_ca)
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def http_json_request(
    base_url: str,
    token: str,
    route: str,
    body: dict | None = None,
    timeout: int = 30,
) -> dict:
    """Envía GET (sin cuerpo) o POST JSON al Endpoint con Bearer token."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")

    url = base_url.rstrip("/") + route
    req = urllib.request.Request(url, headers=headers, data=data)
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        return json.load(resp)


def wait_for_ready(
    base_url: str,
    token: str,
    *,
    request_fn: RequestFn = http_json_request,
    sleep_fn: SleepFn = time.sleep,
    poll_interval_s: float = 2.0,
    deadline_s: float = 600.0,
) -> float:
    """Sondea /v1/models hasta recibir 200 OK con modelos cargados.

    En Nebius, el estado RUNNING solo indica que el contenedor arrancó; mientras
    descarga y carga los pesos en VRAM devuelve HTTP 502.
    """
    start = time.monotonic()
    deadline = start + deadline_s
    last_error = "sin respuesta"

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"Tiempo de espera agotado esperando /v1/models ({last_error}). "
                "Revisa logs en consola y DETÉN el Endpoint."
            )
        try:
            payload = request_fn(base_url, token, "/v1/models", None, int(min(30, remaining)))
            if isinstance(payload, dict) and isinstance(payload.get("data"), list) and payload["data"]:
                return time.monotonic() - start
            last_error = "lista de modelos vacía"
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 502, 503, 504):
                detail = exc.read(300).decode(errors="replace") if exc.fp else ""
                raise RuntimeError(f"HTTP {exc.code} en /v1/models: {detail}") from exc
            last_error = f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = repr(exc)

        sleep_for = min(poll_interval_s, max(0.0, deadline - time.monotonic()))
        if sleep_for > 0:
            sleep_fn(sleep_for)


def generate_single_asset(
    base_url: str,
    token: str,
    *,
    prompt: str,
    seed: int,
    out_path: Path,
    model: str = MODEL_ID,
    size: str = DEFAULT_SIZE,
    steps: int = DEFAULT_STEPS,
    guidance_scale: float = DEFAULT_GUIDANCE,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    timeout: int = 300,
    request_fn: RequestFn = http_json_request,
) -> dict[str, object]:
    """Genera un PNG mediante POST /v1/images/generations, valida cabecera y guarda hash."""
    body = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "n": 1,
        "response_format": "b64_json",
        "num_inference_steps": steps,
        "guidance_scale": guidance_scale,
        "negative_prompt": negative_prompt,
        "seed": seed,
    }
    t0 = time.perf_counter()
    try:
        payload = request_fn(base_url, token, "/v1/images/generations", body, timeout)
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode(errors="replace") if exc.fp else ""
        raise RuntimeError(f"HTTP {exc.code} en /v1/images/generations: {detail}") from exc
    gen_s = time.perf_counter() - t0

    raw_b64 = payload["data"][0]["b64_json"]
    png_bytes = base64.b64decode(raw_b64, validate=True)
    if not png_bytes.startswith(PNG_MAGIC):
        raise ValueError(f"La respuesta no es un PNG válido para {out_path.name}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(png_bytes)
    sha256 = hashlib.sha256(png_bytes).hexdigest()
    return {
        "out_path": str(out_path),
        "gen_s": round(gen_s, 4),
        "bytes": len(png_bytes),
        "sha256": sha256,
    }


def _build_grid(image_paths: list[Path], grid_path: Path, cols: int = 5) -> None:
    """Compone una cuadrícula 5x2 con las 10 imágenes generadas para inspección y publicación."""
    if not image_paths:
        return
    thumbs: list[Image.Image] = []
    thumb_size = (256, 256)
    for p in image_paths:
        with Image.open(p) as im:
            thumbs.append(im.convert("RGB").resize(thumb_size, Image.Resampling.LANCZOS))

    rows = (len(thumbs) + cols - 1) // cols
    pad = 12
    canvas = Image.new(
        "RGB",
        (cols * thumb_size[0] + (cols + 1) * pad, rows * thumb_size[1] + (rows + 1) * pad),
        color=(245, 243, 239),
    )
    draw = ImageDraw.Draw(canvas)
    for idx, tile in enumerate(thumbs):
        r, c = divmod(idx, cols)
        x = pad + c * (thumb_size[0] + pad)
        y = pad + r * (thumb_size[1] + pad)
        canvas.paste(tile, (x, y))
        draw.rectangle([x + 6, y + 6, x + 36, y + 26], fill=(24, 24, 27))
        draw.text((x + 12, y + 10), f"#{idx + 1:02d}", fill=(255, 255, 255))
    canvas.save(grid_path, format="PNG")


def _format_answers_markdown(metrics: dict[str, object]) -> str:
    """Genera respuestas_hw1.md listas para copiar al formulario de DataTalks.Club."""
    cs = metrics["cost_summary"]
    proj = cs["projected_per_asset_usd"]
    median_s = float(cs["median_gen_s"])
    cost_1000 = float(proj["1000"])
    cost_10 = float(proj["10"])
    fixed_usd = float(cs["fixed_cost_usd"])
    marginal_usd = float(cs["marginal_cost_usd"])
    be = cs.get("breakeven_assets")
    be_line = f"{be} activos" if be is not None else "N/A"

    return f"""# Respuestas listas para Homework 1 · Module 1: Make it work

> **Formulario oficial:** https://courses.datatalks.club/production-ai-agents-generative-media/homework/module1
> **Fecha de corrida (UTC):** `{metrics['timestamp_utc']}` · **Región:** `{metrics['region']}`

---

### Pregunta 1
**What is the creative idea behind your asset? Why did you choose this topic? Two or three sentences.**

```text
{metrics['creative_idea_en']}
```

### Pregunta 2
**Which model did you use?**

```text
{metrics['model']}
```

### Pregunta 3
**Which modality?**

- Seleccionar: **`Image`**

### Pregunta 4
**How did you run it?**

- Seleccionar: **`Endpoint`**

### Pregunta 5
**Which GPU did you run on?**

- Seleccionar: **`{metrics['gpu']}`**

### Pregunta 6
**What was your median generation time per media asset, in seconds?**

```text
{median_s:.2f}
```

### Pregunta 7
**What is your projected cost per asset at N = 1000, in USD?**

```text
{cost_1000:.6f}
```

---

## Desglose técnico y económico completo (Lección 1.5)

- **Startup manual (`PROVISIONING -> RUNNING`):** `{metrics['startup_s']:.2f} s`
- **Carga del modelo usada en `F` (`load_s`):** `{metrics['load_s']:.2f} s` *(espera medida en script: `{metrics['load_wait_s']:.2f} s`)*
- **Tarifa GPU usada:** `${metrics['hourly_price_usd']:.4f}/h` (`{metrics['gpu']}` en `{metrics['region']}`)
- **Coste fijo por corrida (`F`):** `${fixed_usd:.6f}`
- **Coste marginal por activo (`c`):** `${marginal_usd:.6f}`
- **Coste proyectado en `N = 10`:** `${cost_10:.6f}/imagen`
- **Coste proyectado en `N = 1000`:** `${cost_1000:.6f}/imagen`
- **Punto de equilibrio (*breakeven*) frente a API `${metrics['api_price_usd']}`/llamada:** `{be_line}`

---

## Borrador opcional para Learning in Public (LinkedIn / X)

```text
Completed Module 1 of Production AI Agents for Generative Media!

I ran {metrics['model']} on Nebius Serverless AI ({metrics['gpu']} preemptible Endpoint) and generated 10 multi-brand studio product assets in one run (grid attached).
It takes {median_s:.2f} s to generate one asset (median of 10).
At 1000 assets, one costs about ${cost_1000:.5f}.

The idea: {metrics['creative_idea_en']}

@DataTalksClub @Nebius
```
"""


def run_homework1(
    *,
    base_url: str,
    token: str,
    out_dir: Path,
    startup_s: float = 0.0,
    load_s_override: float | None = None,
    hourly_price_usd: float = 0.75,
    api_price_usd: float | None = 0.03,
    gpu_name: str = "L40S",
    region: str = "eu-west2",
    size: str = DEFAULT_SIZE,
    steps: int = DEFAULT_STEPS,
    guidance_scale: float = DEFAULT_GUIDANCE,
    request_fn: RequestFn = http_json_request,
    sleep_fn: SleepFn = time.sleep,
) -> dict[str, object]:
    """Ejecuta la corrida completa de 10 activos en 1 sesión y guarda artefactos/métricas."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_url = base_url.strip().rstrip("/").removesuffix("/v1")

    print(f"[1/4] Esperando disponibilidad del modelo en {clean_url} (token ***{token[-4:]})...", flush=True)
    load_wait_s = wait_for_ready(
        clean_url,
        token,
        request_fn=request_fn,
        sleep_fn=sleep_fn,
    )
    effective_load_s = load_s_override if load_s_override is not None else load_wait_s
    print(f"      Endpoint listo en {load_wait_s:.2f} s (load_s efectivo={effective_load_s:.2f} s).", flush=True)

    print("[2/4] Generando 10 activos en una sola corrida...", flush=True)
    assets: list[dict[str, object]] = []
    image_paths: list[Path] = []
    gen_times: list[float] = []

    for item in HW1_PROMPTS:
        idx = int(item["id"])
        slug = str(item["slug"])
        seed = int(item["seed"])
        prompt = str(item["prompt"])
        out_path = out_dir / f"{idx:02d}_{slug}.png"
        res = generate_single_asset(
            clean_url,
            token,
            prompt=prompt,
            seed=seed,
            out_path=out_path,
            size=size,
            steps=steps,
            guidance_scale=guidance_scale,
            request_fn=request_fn,
        )
        gen_times.append(float(res["gen_s"]))
        image_paths.append(out_path)
        assets.append(
            {
                "id": idx,
                "slug": slug,
                "title": item["title"],
                "seed": seed,
                **res,
            }
        )
        print(f"      [{idx:02d}/10] {slug} -> {res['gen_s']:.2f} s ({out_path.name})", flush=True)

    print("[3/4] Construyendo cuadrícula 5x2 y calculando costes...", flush=True)
    grid_path = out_dir / "grid-10-assets.png"
    _build_grid(image_paths, grid_path)

    cost_summary = summarize_hw1_run(
        startup_s=startup_s,
        load_s=effective_load_s,
        gen_times_s=gen_times,
        hourly_price_usd=hourly_price_usd,
        api_price_usd=api_price_usd,
    )

    metrics: dict[str, object] = {
        "schema_version": 1,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": MODEL_ID,
        "modality": "Image",
        "run_mode": "Endpoint",
        "gpu": gpu_name,
        "region": region,
        "size": size,
        "num_inference_steps": steps,
        "guidance_scale": guidance_scale,
        "startup_s": round(startup_s, 4),
        "load_s": round(effective_load_s, 4),
        "load_wait_s": round(load_wait_s, 4),
        "hourly_price_usd": hourly_price_usd,
        "api_price_usd": api_price_usd,
        "creative_idea_en": CREATIVE_IDEA_EN,
        "gen_times_s": gen_times,
        "cost_summary": cost_summary,
        "grid_path": str(grid_path),
        "assets": assets,
    }

    metrics_path = out_dir / "metrics_hw1.json"
    metrics_path.write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    respuestas_path = out_dir / "respuestas_hw1.md"
    respuestas_path.write_text(_format_answers_markdown(metrics), encoding="utf-8")

    print(f"[4/4] Completado. Archivos guardados en: {out_dir}", flush=True)
    return metrics


def _load_config(env_path: Path) -> dict[str, str]:
    """Lee configuración desde .env local y variables de entorno sin exponer secretos."""
    file_vals = dotenv_values(env_path) if env_path.is_file() else {}
    merged: dict[str, str] = {}
    for key in ("BASE_URL", "TOKEN", "HOURLY_PRICE_USD", "GPU_NAME", "REGION"):
        val = os.getenv(key) or file_vals.get(key) or ""
        if isinstance(val, str) and val.strip():
            merged[key] = val.strip()
    return merged


def _run_dry_run(args: argparse.Namespace, cfg: dict[str, str]) -> None:
    """Valida prompts y muestra una SIMULACIÓN de costes a coste $0."""
    print("=== DRY RUN HOMEWORK 1 (COSTE $0 · SIN LLAMADAS HTTP) ===")
    print(f"Modelo:   {MODEL_ID}")
    print(f"GPU:      {args.gpu} ({args.region}) @ ${args.hourly_price:.4f}/h")
    print(f"Resolución: {args.size} · Pasos: {args.steps}")
    print(f"Configuración .env detectada: BASE_URL={'OK' if cfg.get('BASE_URL') else 'FALTA'}, "
          f"TOKEN={'OK' if cfg.get('TOKEN') else 'FALTA'}")
    print("\n10 briefs multimarca configurados:")
    for item in HW1_PROMPTS:
        print(f"  {int(item['id']):02d}. [{item['slug']}] seed={item['seed']} -> {item['title']}")

    sim = summarize_hw1_run(
        startup_s=args.startup_s if args.startup_s > 0 else 90.0,
        load_s=120.0,
        gen_times_s=[1.5] * 10,
        hourly_price_usd=args.hourly_price,
        api_price_usd=args.api_price,
    )
    print("\n[SIMULACIÓN con startup=90s, load=120s, gen=1.5s x 10]:")
    print(json.dumps(sim, indent=2))
    print("\nRecordatorio: al correr en vivo, DETÉN o ELIMINA el Endpoint nada más terminar.")


def _parse_args() -> argparse.Namespace:
    default_env = Path(__file__).resolve().parent / ".env"
    cfg = _load_config(default_env)

    parser = argparse.ArgumentParser(description="Genera 10 activos de Homework 1 y calcula costes.")
    parser.add_argument("--dry-run", action="store_true", help="Valida y simula costes sin gastar GPU.")
    parser.add_argument("--env-file", type=Path, default=default_env, help="Ruta al archivo .env.")
    parser.add_argument("--startup-s", type=float, default=0.0, help="Segundos de PROVISIONING -> RUNNING.")
    parser.add_argument(
        "--load-s",
        type=float,
        default=None,
        help="Sobreescribe load_s real (en s) si el Endpoint ya estaba caliente.",
    )
    parser.add_argument(
        "--hourly-price",
        type=float,
        default=float(cfg.get("HOURLY_PRICE_USD", "0.75")),
        help="Tarifa GPU en USD/hora.",
    )
    parser.add_argument("--api-price", type=float, default=0.03, help="Precio API comparable por imagen ($).")
    parser.add_argument("--gpu", type=str, default=cfg.get("GPU_NAME", "L40S"), help="Nombre de GPU.")
    parser.add_argument("--region", type=str, default=cfg.get("REGION", "eu-west2"), help="Región Nebius.")
    parser.add_argument("--size", type=str, default=DEFAULT_SIZE, help="Tamaño WxH (múltiplo de 32).")
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS, help="Pasos de inferencia.")
    parser.add_argument("--guidance", type=float, default=DEFAULT_GUIDANCE, help="Guidance scale.")
    parser.add_argument("--out-dir", type=Path, default=None, help="Directorio de salida.")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    cfg = _load_config(args.env_file)

    if args.dry_run:
        _run_dry_run(args, cfg)
        return

    base_url = cfg.get("BASE_URL", "")
    token = cfg.get("TOKEN", "")
    if not base_url.startswith("https://") or not token:
        raise SystemExit(
            "Faltan BASE_URL (https://...) o TOKEN en 01-serverless-gpus/.env. "
            "Copia .env.example a .env y rellena los valores de tu Endpoint Nebius."
        )

    out_dir = args.out_dir or (
        Path(__file__).resolve().parents[1]
        / "outputs"
        / "hw1"
        / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )

    metrics = run_homework1(
        base_url=base_url,
        token=token,
        out_dir=out_dir,
        startup_s=args.startup_s,
        load_s_override=args.load_s,
        hourly_price_usd=args.hourly_price,
        api_price_usd=args.api_price,
        gpu_name=args.gpu,
        region=args.region,
        size=args.size,
        steps=args.steps,
        guidance_scale=args.guidance,
    )

    cs = metrics["cost_summary"]
    print("\n" + "=" * 68)
    print("  ¡DETÉN O ELIMINA EL ENDPOINT EN NEBIUS CONSOLE AHORA MISMO!")
    print("  Un Endpoint en estado RUNNING sigue facturando aunque esté ocioso.")
    print("=" * 68)
    print(f"Mediana t_gen (Q6): {cs['median_gen_s']:.2f} s")
    print(f"Coste N=1000  (Q7): ${cs['projected_per_asset_usd']['1000']:.6f}")
    print(f"Respuestas listas:  {out_dir / 'respuestas_hw1.md'}")


if __name__ == "__main__":
    main()
