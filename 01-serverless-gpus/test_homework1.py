"""Tests unitarios y de flujo completo (TDD) para el script de Homework 1."""

from __future__ import annotations

import base64
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest
from PIL import Image

# Permite importar los módulos hermanos aunque el directorio use guiones.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import homework1  # noqa: E402


def _make_png_b64(color: tuple[int, int, int] = (240, 180, 90)) -> str:
    """Genera un PNG válido en base64 de 32x32 píxeles para pruebas offline."""
    img = Image.new("RGB", (32, 32), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_hw1_prompts_son_diez_unicos_y_multimarca() -> None:
    """Valida los 10 prompts: campos requeridos, seeds únicos y sin marcas ni personas."""
    prompts = homework1.HW1_PROMPTS
    assert len(prompts) == 10

    ids = [p["id"] for p in prompts]
    slugs = [p["slug"] for p in prompts]
    seeds = [p["seed"] for p in prompts]

    assert ids == list(range(1, 11))
    assert len(set(slugs)) == 10
    assert len(set(seeds)) == 10
    assert all(isinstance(s, int) for s in seeds)

    terminos_prohibidos = ("waki", "roci", "kusi", "mi casero", "child", "kid", "girl", "boy")
    for item in prompts:
        assert item["title"].strip()
        text_low = item["prompt"].lower()
        assert "no people" in text_low
        assert "no text" in text_low
        for termino in terminos_prohibidos:
            assert termino not in text_low


def test_wait_for_ready_reintenta_502_y_503() -> None:
    """Sondea /v1/models reintentando ante HTTP 502/503 hasta obtener lista no vacía."""
    intentos = {"count": 0}

    def fake_request(base_url: str, token: str, route: str, body=None, timeout: int = 30):
        assert route == "/v1/models"
        intentos["count"] += 1
        if intentos["count"] == 1:
            raise urllib.error.HTTPError(base_url + route, 502, "Bad Gateway", {}, None)
        if intentos["count"] == 2:
            raise urllib.error.HTTPError(base_url + route, 503, "Service Unavailable", {}, None)
        return {"data": [{"id": homework1.MODEL_ID}]}

    slept: list[float] = []
    ready_s = homework1.wait_for_ready(
        "https://example.invalid",
        "tok_test_1234",
        request_fn=fake_request,
        sleep_fn=slept.append,
        poll_interval_s=2.0,
        deadline_s=60.0,
    )

    assert intentos["count"] == 3
    assert len(slept) == 2
    assert ready_s >= 0.0


def test_generate_single_asset_valida_png_y_devuelve_hash(tmp_path: Path) -> None:
    """Decodifica b64_json, valida cabecera PNG, guarda en disco y calcula SHA-256."""
    b64_png = _make_png_b64((10, 120, 200))

    def fake_request(base_url: str, token: str, route: str, body=None, timeout: int = 300):
        assert route == "/v1/images/generations"
        assert body["model"] == homework1.MODEL_ID
        assert body["response_format"] == "b64_json"
        return {"data": [{"b64_json": b64_png}]}

    out_file = tmp_path / "01_test.png"
    result = homework1.generate_single_asset(
        "https://example.invalid",
        "tok_test_1234",
        prompt="studio ceramic mug, no people, no text",
        seed=101,
        out_path=out_file,
        request_fn=fake_request,
    )

    assert out_file.is_file()
    raw = out_file.read_bytes()
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    assert result["gen_s"] >= 0.0
    assert len(result["sha256"]) == 64


def test_run_homework1_completo_simulado(tmp_path: Path) -> None:
    """Ejecuta la corrida simulada de 10 assets y valida PNGs, collage, JSON y respuestas."""
    call_idx = {"i": 0}

    def fake_request(base_url: str, token: str, route: str, body=None, timeout: int = 300):
        if route == "/v1/models":
            return {"data": [{"id": homework1.MODEL_ID}]}
        if route == "/v1/images/generations":
            idx = call_idx["i"]
            call_idx["i"] += 1
            color = ((idx * 23) % 255, (idx * 50) % 255, 180)
            return {"data": [{"b64_json": _make_png_b64(color)}]}
        raise AssertionError(f"Ruta inesperada: {route}")

    out_dir = tmp_path / "hw1_run"
    summary = homework1.run_homework1(
        base_url="https://example.invalid",
        token="tok_secret_9999",
        out_dir=out_dir,
        startup_s=95.0,
        hourly_price_usd=0.75,
        api_price_usd=0.03,
        gpu_name="L40S",
        region="eu-west2",
        request_fn=fake_request,
        sleep_fn=lambda _: None,
    )

    # 10 PNGs individuales + 1 collage 5x2
    pngs = sorted(out_dir.glob("[0-1][0-9]_*.png"))
    assert len(pngs) == 10
    grid_path = out_dir / "grid-10-assets.png"
    assert grid_path.is_file()
    with Image.open(grid_path) as grid_img:
        assert grid_img.width > 32
        assert grid_img.height > 32

    # JSON de métricas completo
    metrics_path = out_dir / "metrics_hw1.json"
    assert metrics_path.is_file()
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    assert metrics["model"] == homework1.MODEL_ID
    assert metrics["gpu"] == "L40S"
    assert metrics["startup_s"] == pytest.approx(95.0)
    assert metrics["cost_summary"]["count"] == 10
    assert "1000" in metrics["cost_summary"]["projected_per_asset_usd"]
    # Nunca debe filtrarse el token en archivos de salida
    assert "tok_secret_9999" not in metrics_path.read_text(encoding="utf-8")

    # Archivo respuestas_hw1.md con las 7 preguntas del formulario oficial
    respuestas_path = out_dir / "respuestas_hw1.md"
    assert respuestas_path.is_file()
    resp_text = respuestas_path.read_text(encoding="utf-8")
    for q_num in range(1, 8):
        assert f"### Pregunta {q_num}" in resp_text
    assert "Endpoint" in resp_text
    assert "L40S" in resp_text
    assert "tok_secret_9999" not in resp_text
    assert summary["cost_summary"]["count"] == 10
