# Media Agents 2026 · Soluciones, Prácticas y Capstone

Repositorio personal de trabajo para el curso [**Production AI Agents for Generative Media**](https://courses.datatalks.club/production-ai-agents-generative-media/) (DataTalks.Club × Nebius, cohorte 2026).

> **Repo oficial del curso (solo lectura):** [`../production-ai-agents-for-media-generation`](../production-ai-agents-for-media-generation) — mantener limpio y actualizar cada lunes con `git pull`.
> **Plan maestro y cronograma diario:** [`../PLAN_MEDIA_AGENTS_2026.md`](../PLAN_MEDIA_AGENTS_2026.md).

---

## Estructura de carpetas

```text
media-agents-2026/
├── 01-serverless-gpus/     # Módulo 1: Make it work + HW1
├── 02-media-agent/         # Módulo 2: Make it intelligent + HW2
├── 03-batch-scale/         # Módulo 3: Make it scale + HW3
├── 04-evals-observability/ # Módulo 4: Make it production-ready
├── capstone/               # Propuesta, código, evals, trazas y memoria del Capstone
├── notas/                  # Diario de aprendizaje y apuntes por sesión
├── pyproject.toml          # Dependencias Python 3.12 (uv)
└── README.md
```

### Convención de nombres dentro de cada módulo

| Archivo | Contenido |
|---|---|
| `homework.ipynb` / `homework.py` | Implementación entregable de la tarea del módulo |
| `X.Y-tema-notas.md` | Apuntes conceptuales y experimentos de la lección `X.Y` |
| `GUIA_TAREA*.md` | Pistas y guías personales (**privadas**, excluidas por `.gitignore`) |

---

## Progreso

| Módulo / Hito | Estado | Entrega / Artefacto | Objetivo interno | Deadline oficial (UTC) |
|---|---|---|---|---|
| **M1 · Serverless GPUs** | En curso | [`01-serverless-gpus/`](01-serverless-gpus/README.md) + [`capstone/proposal.md`](capstone/proposal.md) | Dom 29 nov 2026 | Lun 30 nov 2026, 23:59 |
| **M2 · Multi-Agent Media** | Pendiente | `02-media-agent/` (HW2: Media Agent) | Dom 6 dic 2026 | Lun 7 dic 2026, 23:59 |
| **M3 · Batch at Scale** | Pendiente | `03-batch-scale/` (HW3: 200 registros / 10 Spot Jobs) | Dom 13 dic 2026 | Lun 14 dic 2026, 23:59 |
| **M4 · Evals & Observability** | Pendiente | `04-evals-observability/` (Capstone Brief) | Sáb 19 dic 2026 | Dom 20 dic 2026, 23:59 |
| **Capstone · Attempt 1** | Pendiente | `capstone/` (Batch 100+10, kill/resume, MLflow, SLO) | Mié 13 ene 2027 | Vie 15 ene 2027, 23:59 |
| **Peer Review · Attempt 1** | Pendiente | Revisiones asignadas en la plataforma | Mié 20 ene 2027 | Vie 22 ene 2027, 23:59 |

---

## Entorno local (Python 3.12 + `uv`)

```bash
uv sync --python 3.12 --extra notebooks --extra dev
uv run jupyter lab
```

## Recordatorio operativo de Nebius (anti-facturas)

Al finalizar **cada** sesión con recursos GPU en la nube:
1. Detener o eliminar todos los **Endpoints** (`RUNNING` factura incluso inactivo).
2. Eliminar cualquier **DevLab** creado (detenido sigue cobrando disco).
3. Confirmar que no quedan **Jobs** activos (`nebius ai endpoint list`, `nebius ai job list`, `nebius ai devlab list`) y revisar **Billing → Usage** al día siguiente.
