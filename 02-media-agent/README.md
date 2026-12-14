# Módulo 2 — Agentes de Medios y Bucle de Revisión (Homework 2)

Resolución práctica de la **Tarea 2 (*Media Agent*)** del curso *Production AI Agents for Generative Media (2026)* de DataTalks.Club × Nebius.

## Resumen de ejecución y respuestas verificadas

Todas las ejecuciones se realizaron en vivo contra Nebius Token Factory (`zai-org/GLM-5.3-Flash`) y Nebius Serverless AI (`H100` `spot` en `eu-north1`), con limpieza inmediata de endpoints y jobs al finalizar.

| Pregunta | Tema | Script / Origen | Valor observado | Opción marcada |
| --- | --- | --- | --- | --- |
| **Q1** | Llamadas a herramientas con Endpoint GPU | `hw2_part1_gpu.py` | `3` (`start_endpoint`, `generate_image`, `stop_endpoint`) | **`3`** |
| **Q2** | Opciones generadas en Job con `MAX_OPTIONS=4` (`ModelRetry` en 6 prompts) | `hw2_part1_gpu.py` | `4` (`image-0.png` .. `image-3.png`) | **`4`** |
| **Q3** | Coste por imagen del Job H100 Spot (2.07 USD/h) | `hw2_part1_gpu.py` | `260.41 s` -> `$0.1497` total / `$0.0374` por imagen | **`$0.03`** |
| **Q4** | Imágenes `PASS` con brief corto (sin veto de texto/logos) | `hw2_part2_judge.py` | `2` (`02-first-image.png` y `h100_k01_illustration.png` PASS; `2b_gift_under_stars.webp` RETRY) | **`2`** |
| **Q5** | Consistencia del juez (5 repeticiones × 3 casos = 15 llamadas) | `hw2_part2_judge.py` | `14/15` aciertos (`4/5`, `5/5`, `5/5`) | **`15`** |
| **Q6** | Reseñas en `card.reviews` con `Card(max_batches=1)` | `hw2_part2_judge.py` | `2` reseñas (`card.clips = None`, sin vídeo) | **`2`** |

## Estructura principal

- `03-gpu-tools.ipynb` / `04-judge-loop.ipynb`: notebooks base del módulo.
- `agent_utils.py`, `gen.py`, `gpu_utils.py`, `job_gen.py`: utilidades de agente, cliente de generación, gestión de endpoints/jobs en Nebius y almacenamiento S3.
- `judge-fixtures/`: imágenes de referencia y clip de ejemplo del bucle de revisión.
- `hw2_part1_gpu.py`: runner reproducible para Q1, Q2 y Q3 con limpieza en bloque `finally`.
- `hw2_part2_judge.py`: runner reproducible para Q4, Q5 y Q6 en Token Factory (coste cero de GPU).
- `hw2_q1_q2_q3_results.json` y `hw2_q4_q5_q6_results.json`: registros verificados de las ejecuciones.

## Reproducción local

1. Copiar `.env.example` a `.env` dentro de `02-media-agent/` y completar `NEBIUS_API_KEY`, `BUCKET` y `S3_ENDPOINT_URL` (el archivo `.env` está excluido por `.gitignore`).
2. Configurar las credenciales de Object Storage (`aws configure`) y el perfil `nebius` en `eu-north1`.
3. Ejecutar desde la raíz del repositorio:

```bash
uv run python 02-media-agent/hw2_part2_judge.py
uv run python 02-media-agent/hw2_part1_gpu.py
```
