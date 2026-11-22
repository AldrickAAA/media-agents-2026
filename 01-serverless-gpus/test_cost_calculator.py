"""Tests unitarios y de integración (TDD) para la calculadora de costes y breakeven."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Permite importar el módulo hermano aunque la carpeta use guiones en su nombre.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cost_calculator import (
    analyze_batch_metrics_file,
    breakeven_n,
    compute_fixed_cost,
    compute_marginal_cost,
    compute_rate_per_second,
    projected_cost_per_asset,
    summarize_hw1_run,
)

H100_RUN_JSON = (
    Path(__file__).resolve().parents[2]
    / "production-ai-agents-for-media-generation"
    / "01-consistent-media-generation-on-serverless-gpus"
    / "assets"
    / "example_runs"
    / "h100.json"
)


def test_compute_rate_per_second() -> None:
    """Convierte precio por hora en dólares por segundo y rechaza negativos."""
    assert compute_rate_per_second(4.50) == pytest.approx(0.00125)
    assert compute_rate_per_second(0.0) == 0.0
    with pytest.raises(ValueError):
        compute_rate_per_second(-0.01)


def test_compute_fixed_and_marginal_cost() -> None:
    """Calcula el coste fijo F y el coste marginal c con las fórmulas de la Lección 05."""
    # Ejemplo H100 regular ($4.50/h): startup 157.7 s + load 1143.173 s
    fixed = compute_fixed_cost(startup_s=157.7, load_s=1143.173, hourly_price_usd=4.50)
    marginal = compute_marginal_cost(median_gen_s=78.675, hourly_price_usd=4.50)

    assert fixed == pytest.approx(1.62609, abs=1e-4)
    assert marginal == pytest.approx(0.09834, abs=1e-4)

    with pytest.raises(ValueError):
        compute_fixed_cost(startup_s=-1.0, load_s=10.0, hourly_price_usd=1.0)
    with pytest.raises(ValueError):
        compute_marginal_cost(median_gen_s=-0.5, hourly_price_usd=1.0)


def test_projected_cost_per_asset() -> None:
    """Evalúa F / N + c y valida que N sea entero positivo."""
    assert projected_cost_per_asset(1.63, 0.098, 20) == pytest.approx(0.1795, abs=1e-4)
    with pytest.raises(ValueError):
        projected_cost_per_asset(1.63, 0.098, 0)
    with pytest.raises(ValueError):
        projected_cost_per_asset(1.63, 0.098, -5)


def test_breakeven_n_cases() -> None:
    """Comprueba casos normal, imposible (p <= c) y fijo cero (F == 0)."""
    # H100 regular ($4.50/h) para el paso clip vs fal.ai ($0.2025/clip)
    f_reg = compute_fixed_cost(157.7, 1045.976, 4.50)
    c_reg = compute_marginal_cost(76.675, 4.50)
    assert breakeven_n(f_reg, c_reg, api_price_usd=0.2025) == 15

    # H100 spot ($2.07/h) para el paso clip vs fal.ai ($0.2025/clip)
    f_spot = compute_fixed_cost(157.7, 1045.976, 2.07)
    c_spot = compute_marginal_cost(76.675, 2.07)
    assert breakeven_n(f_spot, c_spot, api_price_usd=0.2025) == 5

    # Si el API por llamada es igual o más barata que el marginal propio -> 0 (nunca)
    assert breakeven_n(1.0, 0.25, api_price_usd=0.25) == 0
    assert breakeven_n(1.0, 0.25, api_price_usd=0.20) == 0

    # Si F == 0 y el API es más cara que c -> breakeven en el primer activo (1)
    assert breakeven_n(0.0, 0.05, api_price_usd=0.10) == 1


def test_analyze_batch_metrics_file_on_h100_run() -> None:
    """Integra con el JSON real de H100 del curso (pipeline completo y paso clip)."""
    assert H100_RUN_JSON.exists(), f"Falta el archivo de ejemplo en {H100_RUN_JSON}"

    full_run = analyze_batch_metrics_file(
        json_path=H100_RUN_JSON,
        hourly_price_usd=4.50,
        startup_s=157.7,
    )
    assert full_run.fixed_cost_usd == pytest.approx(1.63, abs=0.02)
    assert full_run.marginal_cost_usd == pytest.approx(0.098, abs=0.002)
    assert projected_cost_per_asset(
        full_run.fixed_cost_usd, full_run.marginal_cost_usd, 20
    ) == pytest.approx(0.18, abs=0.01)

    clip_reg = analyze_batch_metrics_file(
        json_path=H100_RUN_JSON,
        hourly_price_usd=4.50,
        startup_s=157.7,
        step_name="clip",
        api_price_usd=0.2025,
    )
    assert clip_reg.breakeven_assets == 15

    clip_spot = analyze_batch_metrics_file(
        json_path=H100_RUN_JSON,
        hourly_price_usd=2.07,
        startup_s=157.7,
        step_name="clip",
        api_price_usd=0.2025,
    )
    assert clip_spot.breakeven_assets == 5


def test_summarize_hw1_run() -> None:
    """Resume una corrida de 10 activos para responder las versiones GitHub y web de HW1."""
    gen_times = [4.6, 4.4, 4.3, 4.5, 4.4, 4.42, 4.38, 4.44, 4.41, 4.39]
    summary = summarize_hw1_run(
        startup_s=120.0,
        load_s=90.0,
        gen_times_s=gen_times,
        hourly_price_usd=0.7492,
        api_price_usd=0.01,
    )
    assert summary["median_gen_s"] == pytest.approx(4.405, abs=1e-4)
    assert summary["fixed_cost_usd"] == pytest.approx(210.0 * (0.7492 / 3600.0), abs=1e-6)
    assert summary["marginal_cost_usd"] == pytest.approx(4.405 * (0.7492 / 3600.0), abs=1e-6)
    assert set(summary["projected_per_asset_usd"].keys()) == {"10", "100", "1000"}
    assert summary["projected_per_asset_usd"]["1000"] < summary["projected_per_asset_usd"]["10"]
    assert summary["breakeven_assets"] >= 1
