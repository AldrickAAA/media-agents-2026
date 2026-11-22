# Propuesta de Capstone: Multi-Brand Marketing Media Factory

> Propuesta v1 (Módulo 1 · borrador inicial) siguiendo la plantilla oficial [`projects/proposal-template.md`](../../production-ai-agents-for-media-generation/projects/proposal-template.md).
> **Nota de privacidad y licencia MIT:** Todo el código, esquemas y datasets de este repositorio son **100 % genéricos, multimarca y multimercado**, alimentados exclusivamente con datos sintéticos ficticios (sin marcas comerciales reales, datos personales ni lógica propietaria).

---

### 1. Problema y usuario
- **¿Quién es el usuario o audiencia?**
  Equipos de producto y marketing multimarca que necesitan producir campañas visuales consistentes (keyframe ilustrado, locución de guion y clips animados cortos) a partir de briefs estructurados en distintos mercados e idiomas.
- **¿Qué conjunto de activos multimedia personalizados produce cada ejecución y por qué importa?**
  Cada registro produce un paquete creativo listo para publicación o composición posterior: una imagen clave `1024x1024`, una pista de locución (`MP3`) para piezas con voz (mientras que los formatos de carrusel estático solo consumen la rama visual sin voz) y, en una muestra seleccionada, un clip animado de `5 s` (`MP4`).
  Esto permite pasar de generación artesanal sin control a un pipeline medible con verificación automática de calidad (Judge VLM), recuperación ante interrupciones en GPU Spot y coste unitario trazable por pieza aceptada — respondiendo con métricas reales cuándo el self-hosting en GPU serverless supera a las APIs por llamada.

### 2. Registros de entrada (`CSV` / `JSONL`)
- **Origen del dataset:** `data/campaigns_100.csv` (dataset sintético 100 % ficticio de productos, servicios y arquetipos de marca creados específicamente para este proyecto; sin datos personales ni marcas reales).
- **Esquema (`id` + columnas requeridas):**
  `id`, `brand_archetype`, `product_category`, `audience`, `angle`, `visual_style`, `hero_subject`, `voice_script_hint`, `motion_hint`, `forbidden_elements`
- **Tamaño objetivo del lote para el Capstone:** `100` registros para `image` + `speech`, y una muestra determinista (`seed=42`) de `10` registros escalados a `video` (5 s).

### 3. Modelos GPU de medios (tres modalidades)

| Rol | ID exacto de modelo y revisión | Modalidad | GPU objetivo y preset | Enlace de licencia |
|---|---|---|---|---|
| `image` | `Efficient-Large-Model/Sana_1600M_1024px_diffusers` (`ac0da2ff55fbe434795be0dce883042e4d49e2fc`) | Text-to-image (`1024x1024` PNG) | `gpu-l40s-a` (`1gpu-8vcpu-32gb`) | [Apache-2.0 + Gemma terms](https://huggingface.co/Efficient-Large-Model/Sana_1600M_1024px_diffusers) *(nota: su model card indica uso de investigación; se usa como baseline rápido del curso en L40S y para uso comercial se sustituye por `Qwen/Qwen-Image` o `Tongyi-MAI/Z-Image-Turbo`, ambos Apache-2.0)* |
| `speech` | `hexgrad/Kokoro-82M` (`f3ff3571791e39611d31c381e3a41a3af07b4987`) | Text-to-speech (`MP3` narración) | `gpu-l40s-a` (`1gpu-8vcpu-32gb`) | [Apache-2.0](https://huggingface.co/hexgrad/Kokoro-82M) |
| `video` | `Wan-AI/Wan2.2-TI2V-5B-Diffusers` (`b8fff7315c768468a5333511427288870b2e9635`) *(alternativa H100: `Wan-AI/Wan2.2-I2V-A14B-Diffusers`)* | Image/Text-to-video (`832x480` MP4, `5 s`) | `gpu-l40s-a` (`1gpu-8vcpu-32gb`) *(o `gpu-h100-sxm` para I2V-A14B)* | [Apache-2.0 (uso lícito/no dañino)](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B-Diffusers) |
| `edit` *(opcional consistencia multi-escena)* | `Qwen/Qwen-Image-Edit-2511` | Image editing (`image + text → PNG`) | `gpu-h100-sxm` | [Apache-2.0](https://huggingface.co/Qwen/Qwen-Image-Edit-2511) |

### 4. Pipeline y controles de calidad
- **Flujo (`Brief → Planner LLM → GPU Tools → Judge/Checks → Object Storage`):**
  1. **Plan (`llm` en Token Factory):** transforma el registro CSV y el perfil de formato en JSON estructurado (`copy`, `image_prompt`, `speech_text`, `motion_prompt`).
  2. **Keyframe (`image`) + VLM Judge:** genera el PNG `1024x1024` y lo evalúa con la rúbrica versionada (`PASS` | `RETRY` | `WEAK`). Si devuelve `RETRY`, regenera usando la corrección propuesta hasta un máximo de `2` reintentos (3 intentos totales); si devuelve `WEAK`, detiene el ítem para diagnóstico sin gastar en voz ni vídeo.
  3. **Narration (`speech`):** sintetiza la locución en `MP3` con Kokoro-82M solo cuando el keyframe obtiene `PASS` y el perfil incluye pista de voz.
  4. **Animation (`video`, async Job):** se lanza en formato asíncrono mediante GPU Job con tickets persistidos para los `10` registros muestreados (`seed=42`) que pasaron el Judge.
  5. **Storage & Observability:** los activos finales, `events.jsonl`, `metrics.json`, `summary.json` y las trazas de MLflow se persisten en Object Storage compatible S3.
- **¿Qué paso corre de forma asíncrona (Job o generación de vídeo con ticket)?**
  La generación de vídeo (`video`) y la ejecución paralela del lote (`batch`) corren como **GPU Jobs asíncronos** con tickets persistidos (`intent → submitted → completed`) que guardan `job_id` / `workload_id` y permiten reanudar un run tras un `kill` sin regenerar activos ya aceptados.
- **Dos criterios observables que el Judge / Check verificará antes de aceptar un activo:**
  1. El sujeto principal (`hero_subject`) y el estilo visual (`visual_style`) indicados en el brief aparecen de forma clara y coherente en la escena.
  2. La imagen no contiene texto ilegible o garabateado, logotipos inventados, marcas de agua ni rostros visibles de menores de edad, y respeta íntegramente los `forbidden_elements` del registro.

### 5. Estimación inicial de presupuesto (modelo de costes de la Lección 1.5)
- **Tarifa por hora de GPU (`gpu-l40s-a`, `1gpu-8vcpu-32gb`, `eu-north1`, ref. nov 2026):**
  - On-demand (regular): `$1.5484/h` (`rate = $0.0004301/s`).
  - Preemptible (spot): `$0.7492/h` (`rate = $0.0002081/s`).
  - Fuente: [Nebius Compute pricing](https://docs.nebius.com/compute/resources/pricing) y mediciones base del curso en L40S (`t_gen`: Sana `4.42 s`, Kokoro `1.88 s`, Wan2.2-TI2V-5B `157.49 s`).
- **Desglose estimado a tarifa on-demand (cota conservadora):**
  - **100 imágenes (+20 % reintentos = 120 generaciones) en 2 shard Jobs:**
    - Fijo: `2 × F_image = 2 × $0.1140 = $0.2280`
    - Marginal: `120 × ($0.0004301 × 4.42 s) = $0.2281`
    - Subtotal imagen: `$0.4561`
  - **100 clips de voz en 1 shard Job:**
    - Fijo: `1 × F_speech = $0.1042`
    - Marginal: `100 × ($0.0004301 × 1.88 s) = $0.0809`
    - Subtotal voz: `$0.1851`
  - **10 vídeos (5 s) en 2 shard Jobs:**
    - Fijo: `2 × F_video = 2 × $0.3106 = $0.6212`
    - Marginal: `10 × ($0.0004301 × 157.49 s) = $0.6774`
    - Subtotal vídeo: `$1.2986`
  - **Total estimado on-demand:** **`~$1.94`** para el lote completo del Capstone.
- **Estimación en GPU L40S preemptible (`$0.7492/h`):** **`~$0.94`** (muy por debajo de un límite operativo de `$5.00` por corrida completa, con margen amplio para pruebas de `kill` → `resume`).
