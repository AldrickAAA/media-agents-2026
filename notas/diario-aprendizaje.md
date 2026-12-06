# Diario de aprendizaje · Production AI Agents for Generative Media

Este diario aplica el método de **4 pasos por sesión**:
1. Teoría con propósito (vídeo + lectura).
2. Práctica y experimentación controlada (cambiar parámetros, medir tiempos/costes, provocar fallos).
3. Síntesis activa (rellenar esta ficha en 5–10 min).
4. Higiene cloud (`0` recursos activos en Nebius) + commit local.

---

## Plantilla de sesión

```markdown
### YYYY-MM-DD · Lección X.Y — <Título>

- **Qué entendí (en mis palabras):**
  - ...
- **Métrica o experimento medido:**
  - Modelo / GPU / Región: ...
  - Tiempos (`t_start`, `t_ready`, `t_gen`) y coste (`F`, `c`): ...
- **Fallo, error o sorpresa encontrada:**
  - Qué falló o qué parámetro cambió el comportamiento: ...
- **Cómo se aplica a nuestros proyectos reales (`pukial_flow` / `SASVideo` / otros):**
  - ...
- **Limpieza Nebius verificada:** [ ] Endpoints parados · [ ] Jobs cerrados · [ ] DevLabs eliminados
```

---

## Entradas

### 2026-12-01 a 2026-12-04 · Módulo 1 (Teoría completa 1.1, 1.1b, 1.2, 1.3, 1.4 y 1.5) — Bloque offline \$0 + Activación Nebius

- **Qué entendí (en mis palabras):**
  - **1.1 (Panorama y MDR):** En producción conviene generar de forma escalonada (primero imagen en fotogramas y después animar a vídeo) para ser más certeros, reducir alucinaciones y bajar costes. Los pesos abiertos no equivalen automáticamente a permiso comercial (`Sana` es para aprendizaje/investigación; en producción comercial de `pukial_flow` se usa `Qwen-Image` / `Z-Image-Turbo` `Apache-2.0`), y la VRAM real en ejecución supera al tamaño en disco.
  - **1.1b (Consistencia):** Un mismo `seed` solo fija reproducibilidad con el mismo prompt; para mantener la identidad de un personaje o producto entre escenas hace falta imagen de referencia (`Qwen-Image-Edit-2511`) y usar el fotograma aprobado como base para el Short (*cross-asset*).
  - **1.2 (Endpoints):** Un Endpoint recién creado en estado `RUNNING` devuelve `502` mientras descarga/carga pesos en VRAM (por eso se sondea `/v1/models`). Los modelos open-source sufren con productos físicos reales (mejor partir de foto real del producto) y siempre hay que usar `Stop`/`Delete` al terminar.
  - **1.3 (Contenedores):** `Dockerfile` en capas ordenadas (dependencias abajo, código arriba para no romper la caché), `--platform linux/amd64`, pesos y secretos (`--env-secret`) fuera de la imagen y salidas en `/data` (nunca en `/tmp`, que es efímero).
  - **1.4 (Serving vs Batch):** El Batch Job procesa por lotes sin tiempos muertos de red y se apaga/destruye solo al terminar, protegido con `--dry-run`, `--timeout` y `--restart-policy never`. Las tareas de CPU (`Pillow`, `ffmpeg`) no deben ocupar una GPU `H100` cara.
  - **1.5 (Costes y Breakeven):** `Coste(N) = F/N + c`. En lotes grandes se diluye el coste fijo `F`; si no hay inmediatez gana la GPU con menor coste por pieza (no necesariamente la más rápida); y en Spot son obligatorios tope de precio + *checkpointing* por pieza.
- **Métrica o experimento de referencia:**
  - Vídeo ~`36×` más lento que imagen en L40S (`157.49 s` Wan2.2-TI2V-5B vs `4.42 s` Sana; VRAM pico `27.89 GB` vs `10.91 GB`).
  - Batch vs Endpoint en H100 (`Sana`): `0.78 s/img` (`44 h` / 200k) vs `1.17 s/img` (`65 h` / 200k).
  - *Breakeven* Wan 2.2 vs API externa (`\$0.2025/clip`): `15` clips en H100 regular, `5` clips en H100 Spot.
  - Créditos activados el `2026-12-04`: `\$30.25` en Nebius AI Cloud + `\$30.25` en Nebius Token Factory, con presupuesto `Límite` de `\$15.00/mes` (alertas `50/80/100 %`).
- **Fallo, error o sorpresa encontrada:**
  - El cobro inicial de `\$25` con tarjeta había dejado la cuenta en `Suspended`; al aplicar el código del Builder Program la cuenta pasó a `Active` con `\$30.25` sin necesidad de adelantar el pago de tarjeta.
- **Cómo se aplica a nuestros proyectos reales (`pukial_flow` + Dell R620):**
  - El **Dell R620** (solo CPU + RAM, sin GPU) coordina la web, BD, orquestación y montaje `ffmpeg` (con V1 entera sin voz y carrusel nunca con voz), mientras la inferencia pesada de imagen/vídeo corre en **Batch Jobs Spot** en la nube bajo licencia comercial limpia y con *checkpointing*.
- **Limpieza Nebius verificada:** [x] Endpoints parados (`0`) · [x] Jobs cerrados (`0`) · [x] DevLabs eliminados (`0`) · Consumo `\$0.00`

### 2026-12-06 · Homework 1 — Corrida real en Endpoint Sana (`L40S` preemptible, `eu-north1`)

- **Qué entendí / hice:**
  - Desplegué el Endpoint `Sana_1600M_1024px_diffusers` en `eu-north1` (`L40S` preemptible a `\$0.81/h`, tras descartar `eu-west2` donde solo ofrecía `B300` a `\$18.35/h`) con autenticación Bearer token y ejecuté [`homework1.py`](../01-serverless-gpus/homework1.py) para generar 10 fotografías de producto estilo estudio en una sola corrida.
- **Métrica medida (`metrics_hw1.json`):**
  - Modelo / GPU / Región: `Efficient-Large-Model/Sana_1600M_1024px_diffusers` · `L40S` (`Follows spot price`, `\$0.8100/h`) · `eu-north1`
  - Tiempos: `startup_s = 129.00 s`, `load_s = 49.80 s`, mediana de 10 generaciones `t_gen = 1.93 s` (primera imagen `5.75 s`, siguientes 9 entre `1.88 s` y `2.01 s`).
  - Costes: fijo `F = \$0.040230`, marginal `c = \$0.000435`, proyectado `N = 1000` = `\$0.000476/img`, *breakeven* vs API `\$0.03` = `2` activos.
- **Fallo, error o sorpresa encontrada:**
  - Python `urllib` ignoraba la variable `SSL_CERT_FILE` del entorno al forzar `certifi`, causando `SSLCertVerificationError` mientras el Endpoint ya estaba listo; se corrigió en `_ssl_context()` y se añadió `--load-s` para usar la carga real medida en logs (`49.8 s`).
- **Aplicación a `pukial_flow`:**
  - Confirmado el flujo completo de 10 activos limpios (`no people, no text`) listos para composición de carruseles y reutilización en el Módulo 3.
- **Limpieza Nebius verificada:** [x] Endpoint detenido (`Stopped`) · [x] `0` Jobs · [x] `0` DevLabs · [x] `0` Disks
