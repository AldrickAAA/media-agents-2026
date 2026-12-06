# Módulo 1 · Consistent Media Generation on Serverless GPUs

> **Objetivo interno de entrega:** Domingo 6 de diciembre de 2026 (colchón de 1 día antes del cierre oficial actualizado: lunes 7 dic 23:59 UTC / martes 8 dic 00:59 Madrid).

## Checklist de lecciones y entregables

- [x] **01 · Landscape: Modalities and Model Families** (`01-landscape.md`) + vídeo
- [x] **01b · What "Consistent" Means** (`01b-consistency.md`) — 5 tipos de consistencia + *Model Decision Record*
- [ ] **02 · First Media Generation in a Few Minutes** (`02-first-generation.md`) — *(teoría superada; falta Endpoint Sana L40S preemptible + `nb-first-generation-local.ipynb` + detener Endpoint)*
- [ ] **03 · Containers for Generative AI** (`03-containers.md`) — *(teoría y análisis `Dockerfile.bad` vs `Dockerfile` superados; falta instalar `nebius` CLI)*
- [ ] **04 · Serving vs Batch Inference** (`04-serving-vs-batch.md`) — *(teoría superada; falta Bucket S3 Nebius + `--dry-run` + Job batch y descarga de `metrics_batch.json`)*
- [ ] **05 · Measuring Startup, Load and Generation Costs** (`05-measuring-costs.md`) — *(teoría y `cost_calculator.py` listos; falta pasar `metrics_batch.json` propio)*
- [x] **Homework 1 (`homework1.py` + `hw1-results/`)** — 10 activos en Endpoint Sana L40S (`mediana 1.93 s`, `N=1000 $0.000476`) + listo para envío en plataforma
- [x] **Capstone Proposal** redactado en [`../capstone/proposal.md`](../capstone/proposal.md)

## Nota importante sobre métricas de Homework 1

Existe una diferencia entre la guía actual en GitHub (`cohorts/2026/homework/01-.../homework.md`, actualizada el 17 nov) y el formulario de entrega en `courses.datatalks.club`:
- El `.md` de GitHub pregunta el **coste proyectado en `N = 1000`** (7 preguntas).
- El formulario web pregunta además el **coste marginal `c` en USD**, la **API por llamada comparable (servicio, `$precio/asset`, enlace)** y el **self-host breakeven `N`** (`ceil(F / (p - c))`) (8 preguntas).

**Regla de trabajo:** en este módulo registraremos **todas** las métricas en nuestro artefacto de HW1 (`t_start`, `t_ready`, mediana de 10 `t_gen`, `F`, `c`, proyección en `N = 1000`, precio `p` de API externa con link y `N_breakeven`) para responder sin sorpresas.

## Materiales de estudio y herramientas creadas

| Archivo | Propósito |
|---|---|
| [`1.1-video-transcripcion-y-estudio.md`](1.1-video-transcripcion-y-estudio.md) | Análisis capítulo a capítulo + transcripción completa traducida del vídeo de L01 |
| [`1.1-video-transcript-en.txt`](1.1-video-transcript-en.txt) | Transcripción literal original en inglés con timestamps (`00:00`–`18:42`) |
| [`1.1-landscape-y-consistencia-notas.md`](1.1-landscape-y-consistencia-notas.md) | Resumen técnico L01 + L01b y *Model Decision Records* de tu proyecto |
| [`1.2-video-transcripcion-y-estudio.md`](1.2-video-transcripcion-y-estudio.md) | Análisis capítulo a capítulo + transcripción completa traducida del vídeo de L02 |
| [`1.2-video-transcript-en.txt`](1.2-video-transcript-en.txt) | Transcripción literal original en inglés de L02 (`00:00`–`14:24`) |
| [`1.3-video-transcripcion-y-estudio.md`](1.3-video-transcripcion-y-estudio.md) | Análisis capítulo a capítulo + transcripción completa traducida del vídeo de L03 |
| [`1.3-video-transcript-en.txt`](1.3-video-transcript-en.txt) | Transcripción literal original en inglés de L03 (`00:00`–`09:06`) |
| [`1.3-contenedores-gpu-notas.md`](1.3-contenedores-gpu-notas.md) | Guía de Dockerfiles GPU (`Dockerfile.bad` vs `Dockerfile` y `.dockerignore`) |
| [`1.4-video-transcripcion-y-estudio.md`](1.4-video-transcripcion-y-estudio.md) | Análisis capítulo a capítulo + transcripción completa traducida del vídeo de L04 |
| [`1.4-video-transcript-en.txt`](1.4-video-transcript-en.txt) | Transcripción literal original en inglés de L04 (`00:00`–`16:15`) |
| [`1.5-video-transcripcion-y-estudio.md`](1.5-video-transcripcion-y-estudio.md) | Análisis capítulo a capítulo + transcripción completa traducida del vídeo de L05 |
| [`1.5-video-transcript-en.txt`](1.5-video-transcript-en.txt) | Transcripción literal original en inglés de L05 (`00:00`–`10:34`) |
| [`1.5-costes-y-breakeven-notas.md`](1.5-costes-y-breakeven-notas.md) | Fórmulas de costes unitarios, comparativa GPUs y guía de *breakeven* |
| [`cost_calculator.py`](cost_calculator.py) · [`test_cost_calculator.py`](test_cost_calculator.py) | Calculadora verificada con TDD (`pytest`) para HW1 y presupuestos |
| [`homework1.py`](homework1.py) · [`test_homework1.py`](test_homework1.py) | Runner TDD de Homework 1 (10 activos en 1 corrida + métricas y respuestas) |
| [`hw1-results/grid-10-assets.png`](hw1-results/grid-10-assets.png) · [`respuestas_hw1.md`](hw1-results/respuestas_hw1.md) | Collage `5x2`, métricas sanitizadas (`metrics_hw1.json`) y respuestas de HW1 |
