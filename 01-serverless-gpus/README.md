# Módulo 1 · Consistent Media Generation on Serverless GPUs

> **Objetivo interno de entrega:** Domingo 29 de noviembre de 2026 (colchón de 1 día antes del cierre oficial el lunes 30 nov 23:59 UTC / martes 1 dic 00:59 Madrid).

## Checklist de lecciones y entregables

- [ ] **01 · Landscape: Modalities and Model Families** (`01-landscape.md`) + vídeo
- [ ] **01b · What "Consistent" Means** (`01b-consistency.md`) — 5 tipos de consistencia + *Model Decision Record*
- [ ] **02 · First Media Generation in a Few Minutes** (`02-first-generation.md`) — Endpoint Sana L40S preemptible + `nb-first-generation-local.ipynb` + **detener Endpoint**
- [ ] **03 · Containers for Generative AI** (`03-containers.md`) — `Dockerfile.bad` vs `Dockerfile` + `.dockerignore` + instalar `nebius` CLI
- [ ] **04 · Serving vs Batch Inference** (`04-serving-vs-batch.md`) — Bucket S3 Nebius + `--dry-run` + Job batch y descarga de `metrics_batch.json`
- [ ] **05 · Measuring Startup, Load and Generation Costs** (`05-measuring-costs.md`) — `nb-measuring-costs.ipynb` (fijo `F`, marginal `c`, comparativa GPUs, spot y *breakeven* `N`)
- [ ] **Homework 1 (`homework.ipynb` o `homework.py`)** + envío en plataforma
- [ ] **Capstone Proposal** redactado en [`../capstone/proposal.md`](../capstone/proposal.md)

## Nota importante sobre métricas de Homework 1

Existe una diferencia entre la guía actual en GitHub (`cohorts/2026/homework/01-.../homework.md`, actualizada el 17 nov) y el formulario de entrega en `courses.datatalks.club`:
- El `.md` de GitHub pregunta el **coste proyectado en `N = 1000`** (7 preguntas).
- El formulario web pregunta además el **coste marginal `c` en USD**, la **API por llamada comparable (servicio, `$precio/asset`, enlace)** y el **self-host breakeven `N`** (`ceil(F / (p - c))`) (8 preguntas).

**Regla de trabajo:** en este módulo registraremos **todas** las métricas en nuestro artefacto de HW1 (`t_start`, `t_ready`, mediana de 10 `t_gen`, `F`, `c`, proyección en `N = 1000`, precio `p` de API externa con link y `N_breakeven`) para responder sin sorpresas.
