# Módulo 3 — Factory Scale Challenge (Homework 3)

Resolución práctica de la **Tarea 3 (*Factory Scale Challenge*)** del curso *Production AI Agents for Generative Media (2026)* de DataTalks.Club × Nebius.

## Resumen de la ejecución verificada (`hw3-studio-01`)

Ejecución real sobre **Nebius Serverless AI** (`gpu-h100-sxm`, Spot en `eu-north1`, tarifa observada `$2.24 / GPU-hour`, `--restart-policy never`) con `200` órdenes de fotografía editorial limpia (1 objeto héroe centrado, fondo neutro, sin personas humanas ni texto/logos) repartidas en **8 shards disjuntos de 25 órdenes**.

| Pregunta | Tema | Resultado verificado | Valor enviado |
| --- | --- | --- | --- |
| **Q1** | Minutos desde el primer Job hasta el final | `35.83 min` (`29.64 min` GPUs + revisión del juez) | **`35.83`** |
| **Q2** | Máximo de Spot Jobs simultáneos | Ola `group-02..05` (`4` en paralelo) | **`4`** |
| **Q3** | Coste total estimado en USD (GPU + corte/resume + juez) | `$2.3222` GPU + `$0.0167` juez = `$2.3389` | **`2.34`** |
| **Q4** | Fotos ya guardadas redibujadas en el *resume* | `k01..k08` previas vs `k09..k25` en *resume* (`SHA-256` intactos) | **`0`** |

### Métricas clave adicionales (`summary.json`)

- **Outcome:** `completed` (`200 / 200` PNGs íntegras `512×512` con marcador `IEND`, `200 / 200` evaluadas).
- **Juez fijo (sin fallback):** `google/gemma-3-27b-it` (`temperature=0`, JSON Schema, un único mensaje `user` con imagen PNG y caché `SHA-256`).
- **Tasa de aceptación (`PASS`):** `85 / 200` (**`42.5 %`**), por encima del piso justificado de `40 %`.
- **Coste por imagen aceptada (`cost_per_pass`):** `$2.3389 / 85` = **`$0.0275` por `PASS`**.
- **Limpieza verificada:** `0` Jobs activos y `0` Endpoints `RUNNING` (`group-01` en `Cancelled`, los otros `8` en `Completed`).

### Límites fijados antes de lanzar

- **Presupuesto (`--budget-usd`):** `4.00 USD` (admisión previa antes de alquilar GPU y freno entre olas).
- **Deadline (`--deadline-minutes`):** `120 min` (con `--timeout 1h` por Job).
- **Piso de aceptación (`--min-acceptance`):** `0.40` (justificado frente al `48 %` real de la lección 3.3 para evitar paradas prematuras por varianza de lote sin perder control de calidad).

### Prueba de interrupción y recuperación Spot

1. `group-01` (`k01..k25`) se canceló automáticamente tras detectar `2` claves PNG en S3 (`CANCELLED`).
2. Ya en estado terminal se validaron las PNGs íntegras (`IEND` + `Image.verify()` + `Image.load()` + `SHA-256`): **`k01..k08`** (`8` fotos).
3. `group-01-resume` recibió **únicamente `k09..k25`** (`17` pendientes).
4. Se comprobó intersección vacía (**`regenerated_count = 0`**) y huellas `SHA-256` idénticas en `k01..k08`.

## Archivos principales

- `kids_raw_200.csv`: copia base de las 200 órdenes de la cohorte.
- `prepare_orders.py`: genera `orders_200.csv` (1 objeto héroe limpio por fila), utilidades de validación (`is_complete_png`, `split_into_shards`, `missing_orders`, `make_order_brief`).
- `orders_200.csv`: 200 órdenes validadas contra `load_kids` y `write_text` del worker oficial (`santa-worker:v0.1.0`).
- `hw3_runner.py`: controlador modular reutilizable (`check`, `dry-run`, `run`, `judge`) con recibos atómicos idempotentes, cancelación segura en `finally`, recuperación automática ante cortes Spot y caché del juez sin envenenamiento ante errores HTTP/red.
- `test_hw3_prep.py` y `test_hw3_runner.py`: pruebas unitarias TDD (`pytest` + `ruff`).
- `summary.json`: resumen oficial de la corrida (`12` claves del template de Homework 3).

## Reproducción local

Requiere perfil `nebius` CLI en `eu-north1`, bucket S3 configurado (`aws configure`) y archivo `.env` local (excluido por `.gitignore`) con `NEBIUS_API_KEY` y `BUCKET`.

```bash
uv run python 03-batch-scale/prepare_orders.py
uv run python 03-batch-scale/hw3_runner.py check
uv run python 03-batch-scale/hw3_runner.py dry-run --run-id hw3-studio-01
uv run python 03-batch-scale/hw3_runner.py run --run-id hw3-studio-01 --parallel 4 --budget-usd 4.00 --spot-rate 2.24 --deadline-minutes 120 --min-acceptance 0.40 --interrupt-after 2
uv run python 03-batch-scale/hw3_runner.py judge --run-id hw3-studio-01 --spot-rate 2.24 --min-acceptance 0.40
```
