# Propuesta de Capstone (1 página)

> Plantilla basada en `production-ai-agents-for-media-generation/projects/proposal-template.md`.
> Completar al cierre del Módulo 1 (objetivo interno: **domingo 29 de noviembre de 2026**).

---

### 1. Problema y usuario
- **¿Quién es el usuario o audiencia?**
  *(Pendiente de confirmar el proyecto elegido: p. ej., equipos de marketing multimarca sin rostro humano de producto/servicio, con catálogo sintético de 100 piezas).*
- **¿Qué conjunto de activos multimedia personalizados produce cada ejecución y por qué importa?**
  *(Pendiente de completar tras elegir proyecto).*

### 2. Registros de entrada (`CSV` o `JSONL`)
- **Origen del dataset (sintético o propio):**
  *(Debe ser sintético o público para poder publicarse bajo licencia MIT sin exponer datos ni marcas internas).*
- **Esquema (`id` + columnas requeridas):**
  - `id`, ...
- **Tamaño objetivo del lote para el Capstone:** `100` registros para imagen/audio y muestra determinista (`seed=42`) de `10` registros para vídeo.

### 3. Modelos GPU de medios (mínimo dos modalidades)

| Rol | ID exacto de modelo y revisión | Modalidad | GPU objetivo y preset | Enlace de licencia |
|---|---|---|---|---|
| Modelo 1 (`image`) | | Text-to-image | | |
| Modelo 2 (`speech` / `video`) | | | | |
| Modelo 3 opcional (`video` / `speech`) | | | | |

### 4. Pipeline y controles de calidad
- **Flujo (`Brief → Planner LLM → GPU Tools → Judge/Checks → Object Storage`):**
  1. ...
- **¿Qué paso corre de forma asíncrona (Job o generación de vídeo con ticket)?**
  - ...
- **Dos criterios observables que el Judge / Check verificará antes de aceptar un activo:**
  1. ...
  2. ...

### 5. Estimación inicial de presupuesto (modelo de costes de la Lección 1.5)
- **Tarifa por hora de GPU (`$/h`) y enlace de fuente:**
- **Coste marginal por activo (`c = rate × t_gen`) para cada modelo:**
- **Coste fijo de arranque + carga (`F = rate × (t_start + t_ready)`) por ejecución de worker:**
- **Coste total GPU estimado para el lote del Capstone (`100` registros imagen/voz + `10` vídeos + `~20%` margen de reintentos):**
