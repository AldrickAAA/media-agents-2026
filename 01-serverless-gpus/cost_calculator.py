"""Calculadora de costes unitarios y breakeven para cargas multimedia en GPUs serverless.

Implementa las fórmulas de la Lección 1.5 (fijo F, marginal c, coste proyectado F/N + c
y punto de equilibrio frente a APIs por llamada) para Homework 1 y presupuestos propios.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from dataclasses import dataclass
from pathlib import Path

SECONDS_PER_HOUR = 3600.0

# Tarifas de referencia leídas en la Lección 05 (nov 2026) para los 3 runs del curso.
COURSE_GPU_PRICES: dict[str, dict[str, object]] = {
    "h100": {
        "label": "H100 (eu-north1)",
        "regular_usd_h": 4.50,
        "spot_usd_h": 2.07,
    },
    "h200": {
        "label": "H200 (eu-north1)",
        "regular_usd_h": 5.40,
        "spot_usd_h": 2.48,
    },
    "rtx-pro-6000": {
        "label": "RTX PRO 6000 (uk-south2)",
        "regular_usd_h": 1.80,
        "spot_usd_h": 1.38,
    },
}


@dataclass(frozen=True)
class BatchCostReport:
    """Resultado completo del análisis de costes de una corrida batch o de un paso."""

    gpu: str
    region: str
    step_name: str
    hourly_price_usd: float
    startup_s: float
    load_s: float
    median_gen_s: float
    fixed_cost_usd: float
    marginal_cost_usd: float
    projected_per_asset_usd: dict[str, float]
    breakeven_assets: int | None


def _validate_non_negative(name: str, value: float) -> float:
    """Valida que un valor numérico sea finito y mayor o igual que cero."""
    if isinstance(value, bool) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} debe ser un número finito >= 0 (recibido: {value!r})")
    return float(value)


def compute_rate_per_second(hourly_price_usd: float) -> float:
    """Convierte el precio por hora en USD a tarifa por segundo."""
    hourly = _validate_non_negative("hourly_price_usd", hourly_price_usd)
    return hourly / SECONDS_PER_HOUR


def compute_fixed_cost(
    startup_s: float,
    load_s: float,
    hourly_price_usd: float,
    idle_s: float = 0.0,
) -> float:
    """Calcula el coste fijo por ejecución F = rate * (startup + load + idle)."""
    startup = _validate_non_negative("startup_s", startup_s)
    load = _validate_non_negative("load_s", load_s)
    idle = _validate_non_negative("idle_s", idle_s)
    rate = compute_rate_per_second(hourly_price_usd)
    return rate * (startup + load + idle)


def compute_marginal_cost(median_gen_s: float, hourly_price_usd: float) -> float:
    """Calcula el coste marginal por activo c = rate * mediana(t_gen)."""
    gen_s = _validate_non_negative("median_gen_s", median_gen_s)
    rate = compute_rate_per_second(hourly_price_usd)
    return rate * gen_s


def projected_cost_per_asset(
    fixed_cost_usd: float,
    marginal_cost_usd: float,
    n: int,
) -> float:
    """Calcula el coste medio proyectado por activo para un lote de N activos: F / N + c."""
    fixed = _validate_non_negative("fixed_cost_usd", fixed_cost_usd)
    marginal = _validate_non_negative("marginal_cost_usd", marginal_cost_usd)
    if isinstance(n, bool) or n < 1:
        raise ValueError(f"n debe ser un entero >= 1 (recibido: {n!r})")
    return fixed / n + marginal


def breakeven_n(
    fixed_cost_usd: float,
    marginal_cost_usd: float,
    api_price_usd: float,
) -> int:
    """Devuelve el lote mínimo N donde self-hosting iguala o mejora al API por llamada.

    Sigue la convención del curso: devuelve 0 cuando el API ya es igual o más barata
    que el coste marginal propio (p <= c), es decir, self-hosting nunca gana.
    """
    fixed = _validate_non_negative("fixed_cost_usd", fixed_cost_usd)
    marginal = _validate_non_negative("marginal_cost_usd", marginal_cost_usd)
    api_price = _validate_non_negative("api_price_usd", api_price_usd)

    if api_price <= marginal:
        return 0
    return max(1, math.ceil(fixed / (api_price - marginal)))


def analyze_batch_metrics_file(
    json_path: str | Path,
    hourly_price_usd: float,
    startup_s: float = 0.0,
    step_name: str | None = None,
    api_price_usd: float | None = None,
    counts: tuple[int, ...] = (1, 10, 20, 200, 1000),
) -> BatchCostReport:
    """Analiza un `metrics_batch.json` del curso para el pipeline completo o un paso."""
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    steps: dict[str, dict] = data["steps"]

    if step_name is not None:
        if step_name not in steps:
            raise KeyError(f"El paso {step_name!r} no existe en {json_path}")
        step = steps[step_name]
        load_s = float(step.get("load_s") or 0.0)
        latencies = [float(v) for v in step["latency_s"].values()]
        target_label = step_name
    else:
        load_s = sum(float(s["load_s"]) for s in steps.values() if s.get("load_s") is not None)
        first_step = next(iter(steps.values()))
        item_ids = list(first_step["latency_s"].keys())
        latencies = [
            sum(float(step["latency_s"][item_id]) for step in steps.values())
            for item_id in item_ids
        ]
        target_label = "all"

    if not latencies:
        raise ValueError(f"No hay mediciones de latencia en {json_path}")

    median_gen_s = statistics.median(latencies)
    fixed_usd = compute_fixed_cost(startup_s, load_s, hourly_price_usd)
    marginal_usd = compute_marginal_cost(median_gen_s, hourly_price_usd)
    projected = {
        str(n): projected_cost_per_asset(fixed_usd, marginal_usd, n)
        for n in counts
    }
    be = breakeven_n(fixed_usd, marginal_usd, api_price_usd) if api_price_usd is not None else None

    return BatchCostReport(
        gpu=str(data.get("gpu", "unknown")),
        region=str(data.get("region", "unknown")),
        step_name=target_label,
        hourly_price_usd=float(hourly_price_usd),
        startup_s=float(startup_s),
        load_s=load_s,
        median_gen_s=median_gen_s,
        fixed_cost_usd=fixed_usd,
        marginal_cost_usd=marginal_usd,
        projected_per_asset_usd=projected,
        breakeven_assets=be,
    )


def summarize_hw1_run(
    startup_s: float,
    load_s: float,
    gen_times_s: list[float],
    hourly_price_usd: float,
    api_price_usd: float | None = None,
) -> dict[str, object]:
    """Calcula todas las métricas requeridas por Homework 1 (GitHub y formulario web)."""
    if not gen_times_s:
        raise ValueError("Se requiere al menos un tiempo de generación en gen_times_s")
    for idx, t in enumerate(gen_times_s):
        _validate_non_negative(f"gen_times_s[{idx}]", t)

    median_s = statistics.median(gen_times_s)
    fixed_usd = compute_fixed_cost(startup_s, load_s, hourly_price_usd)
    marginal_usd = compute_marginal_cost(median_s, hourly_price_usd)
    projected = {
        str(n): projected_cost_per_asset(fixed_usd, marginal_usd, n)
        for n in (10, 100, 1000)
    }
    be = breakeven_n(fixed_usd, marginal_usd, api_price_usd) if api_price_usd is not None else None

    return {
        "count": len(gen_times_s),
        "median_gen_s": median_s,
        "fixed_cost_usd": fixed_usd,
        "marginal_cost_usd": marginal_usd,
        "projected_per_asset_usd": projected,
        "breakeven_assets": be,
    }


def _print_course_comparison(startup_s: float, fal_clip_price_usd: float) -> None:
    """Imprime la tabla comparativa sobre los tres runs reales de la Lección 05."""
    runs_dir = (
        Path(__file__).resolve().parents[2]
        / "production-ai-agents-for-media-generation"
        / "01-consistent-media-generation-on-serverless-gpus"
        / "assets"
        / "example_runs"
    )
    print(f"=== Comparativa Lección 05 (startup={startup_s:.1f}s, fal_clip=${fal_clip_price_usd:.4f}) ===")
    print("\n1) Tarjeta completa (6 pasos) a precio regular:")
    print(f"{'GPU':<28}{'t_gen(s)':>10}{'F ($)':>9}{'c ($)':>10}{'N=20':>10}{'N=200':>10}{'N=1000':>10}")
    for key, cfg in COURSE_GPU_PRICES.items():
        rep = analyze_batch_metrics_file(
            runs_dir / f"{key}.json",
            hourly_price_usd=float(cfg["regular_usd_h"]),
            startup_s=startup_s,
        )
        p20 = rep.projected_per_asset_usd["20"]
        p200 = rep.projected_per_asset_usd["200"]
        p1000 = rep.projected_per_asset_usd["1000"]
        print(
            f"{cfg['label']:<28}{rep.median_gen_s:>10.2f}{rep.fixed_cost_usd:>9.3f}"
            f"{rep.marginal_cost_usd:>10.4f}{p20:>10.4f}{p200:>10.4f}{p1000:>10.4f}"
        )

    print("\n2) Solo paso 'clip' (Wan2.2) vs API fal.ai ($0.2025/clip):")
    print(f"{'GPU':<28}{'t_clip(s)':>10}{'BE regular':>12}{'BE spot':>10}")
    for key, cfg in COURSE_GPU_PRICES.items():
        reg = analyze_batch_metrics_file(
            runs_dir / f"{key}.json",
            hourly_price_usd=float(cfg["regular_usd_h"]),
            startup_s=startup_s,
            step_name="clip",
            api_price_usd=fal_clip_price_usd,
        )
        spot = analyze_batch_metrics_file(
            runs_dir / f"{key}.json",
            hourly_price_usd=float(cfg["spot_usd_h"]),
            startup_s=startup_s,
            step_name="clip",
            api_price_usd=fal_clip_price_usd,
        )
        print(
            f"{cfg['label']:<28}{reg.median_gen_s:>10.2f}"
            f"{reg.breakeven_assets:>12}{spot.breakeven_assets:>10}"
        )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Calculadora de costes y breakeven para Módulo 1 y Homework 1."
    )
    parser.add_argument(
        "--compare-course-runs",
        action="store_true",
        help="Compara H100, H200 y RTX PRO 6000 usando los JSON oficiales del curso.",
    )
    parser.add_argument("--hw1", action="store_true", help="Resume una corrida de Homework 1.")
    parser.add_argument("--startup", type=float, default=157.7, help="Tiempo de arranque en s.")
    parser.add_argument("--load", type=float, default=0.0, help="Tiempo de carga del modelo en s.")
    parser.add_argument(
        "--gen-times",
        type=str,
        default="",
        help="Lista de tiempos de generación separados por coma (en segundos).",
    )
    parser.add_argument("--hourly-price", type=float, default=0.7492, help="Tarifa GPU ($/h).")
    parser.add_argument("--api-price", type=float, default=None, help="Precio API comparable ($).")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    if args.compare_course_runs:
        _print_course_comparison(startup_s=args.startup, fal_clip_price_usd=0.2025)
    if args.hw1:
        if not args.gen_times.strip():
            raise SystemExit("Indica --gen-times con los tiempos separados por coma.")
        times = [float(x.strip()) for x in args.gen_times.split(",") if x.strip()]
        res = summarize_hw1_run(
            startup_s=args.startup,
            load_s=args.load,
            gen_times_s=times,
            hourly_price_usd=args.hourly_price,
            api_price_usd=args.api_price,
        )
        print(json.dumps(res, indent=2))
    if not args.compare_course_runs and not args.hw1:
        _print_course_comparison(startup_s=args.startup, fal_clip_price_usd=0.2025)


if __name__ == "__main__":
    main()
