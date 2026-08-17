# Motor de Contenido para Redes Sociales

Motor unificado que reemplaza a los 6 agentes independientes (guión, imágenes,
audio, subtítulos, música, edición) por una sola API FastAPI. Genera videos
completos para YouTube, Instagram, Facebook y TikTok mediante transición de
imágenes (Ken Burns + crossfade), sin usar un modelo de IA para generar video
directamente -- pensado para correr en una laptop con recursos limitados
(16GB RAM, RTX 5050 de 8GB VRAM).

## Por qué se unificó

Cada agente por separado descargaba su propia copia de PyTorch+CUDA (~2.6GB) y
del resto de librerías compartidas, y el flujo de trabajo requería pasar JSON
manualmente entre agentes. Ahora todo vive en un solo proceso Python: una sola
instalación de dependencias, y el propio motor arma internamente el JSON que
cada paso necesita del anterior.

**Lo que NO cambió:** cada módulo sigue cargando su modelo en VRAM solo cuando
lo necesita y lo libera inmediatamente después (igual que los agentes
originales) -- indispensable para compartir 8GB de VRAM entre 4 modelos
distintos. Un `asyncio.Lock` global (`app/core/gpu_lock.py`) garantiza que
nunca haya dos módulos con modelo cargado en VRAM al mismo tiempo, incluso si
llegan requests concurrentes por Swagger.

## Arquitectura

```
motor-contenido/
├── app/
│   ├── main.py                 # arma la app FastAPI, incluye todos los routers
│   ├── orchestrator.py         # pipeline maestro: encadena y fusiona JSON automáticamente
│   ├── core/
│   │   ├── settings.py         # lectura de config/settings_*.json y prompts/*.txt
│   │   ├── gpu_lock.py         # lock global de VRAM compartida
│   │   └── debug_store.py      # guardado opcional de JSON/archivos intermedios
│   └── modules/
│       ├── guion/               -> /guion/generar-guion
│       ├── imagenes/            -> /imagenes/generar-imagenes
│       ├── audio/                -> /audio/generar-audio
│       ├── subtitulos/          -> /subtitulos/generar-subtitulos
│       ├── musica/               -> /musica/generar-musica
│       ├── edicion/              -> /edicion/editar-video
│       └── orchestrator_models.py  # JSON de entrada/salida del pipeline completo
├── config/            # settings_general.json + un settings_<modulo>.json por funcionalidad
├── prompts/           # todos los prompts en .txt -- nada de prompts hardcodeados en el código
├── voices/            # tus WAV+TXT de referencia de voz (ver voices/README.md)
├── scripts/           # decodificadores manuales de base64 (opcionales, ver más abajo)
├── output/            # videos finales + JSON/archivos de debug (se crea en runtime)
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

Cada módulo mantiene su propio `models.py` (Pydantic), `service.py` (lógica +
carga/descarga de modelo) y `router.py` (endpoint FastAPI) -- internamente el
motor sigue funcionando "como si existiera cada agente", tal como pediste,
así que puedes seguir probando cada paso por separado desde Swagger
(`/docs`) exactamente igual que antes.

## El endpoint maestro: `/generar-video`

Recibe el único JSON de entrada que pediste, con **todos los campos
obligatorios**:

```json
{
  "nicho": "historias de misterio y terror narrado",
  "audiencia": "adultos jóvenes de 18-35 años que disfrutan del true crime y las leyendas urbanas",
  "tema_del_video": "una leyenda urbana sobre una casa abandonada en un pueblo mexicano",
  "tono": "narrativo, envolvente, con suspenso creciente",
  "duracion_objetivo": "10 min",
  "idioma": "es",
  "cta": "suscribirse al canal y comentar si conocen una leyenda similar",
  "instrucciones_especiales": "evitar groserías, no mencionar marcas registradas"
}
```

Y ejecuta automáticamente: **guión → imágenes → audio → subtítulos → música →
edición**, fusionando internamente el JSON que necesita cada paso (ej.
subtítulos necesita el guión + las duraciones reales del audio; música
necesita las duraciones del audio + nicho/tono/tema/audiencia del guión para
construir su prompt). Todo bajo un único `run_id` compartido, para que los
archivos de una misma corrida queden juntos en `output/<run_id>/`.

## Por qué ya no hay parámetros opcionales en el body

Antes, cada agente aceptaba parámetros opcionales de generación (estilo,
aspect ratio, pasos de inferencia, velocidad de voz, zoom, etc.) que cuando
venían `null` cae a `config/default_config.json`. El requerimiento pide que
esto quede **prohibido**: los parámetros de generación ahora viven
**exclusivamente** en `config/settings_<módulo>.json`, y **se releen en cada
petición** (puedes editarlos sin reiniciar el motor).

Los request bodies de cada endpoint individual solo llevan los *datos* que ese
paso necesita del paso anterior (ej. `/imagenes/generar-imagenes` necesita
`hook/scenes/cta` con sus `visual_description`) -- eso no es un parámetro de
generación configurable, es el contenido con el que trabaja el paso. `music` y
`subtitles` siguen siendo bloques de datos *opcionales* dentro de
`/edicion/editar-video` (puedes editar sin música o sin subtítulos quemados),
pero eso es presencia/ausencia de contenido, no un knob de generación.

## `settings_general.json`: modo debug y guardado

```json
{
  "debug_mode": true,
  "output_dir": "output",
  "debug_dir": "output/_debug",
  "guardar_json": { "guion": true, "imagenes": true, "audio": true, "subtitulos": true, "musica": true, "edicion": true },
  "guardar_archivos": { "guion": true, "imagenes": true, "audio": true, "subtitulos": true, "musica": true }
}
```

- `debug_mode` + `guardar_json.<módulo>`: guarda el JSON de salida de ese
  módulo en `output/_debug/<run_id>/<módulo>.json`.
- `guardar_archivos.<módulo>`: decodifica y guarda los archivos binarios
  (imágenes/audio/música) o de texto (subtítulos) de ese módulo en
  `output/<run_id>/<módulo>/`. Independiente de `debug_mode`.
- El video final de `/edicion/editar-video` (y del pipeline completo) **siempre**
  se guarda en `output/<run_id>/video_final/`, ya que es el entregable, no un
  archivo de depuración.

Si llamas a un endpoint individual desde Swagger (fuera del pipeline
completo), cada llamada genera su propio `run_id` nuevo.

## Nada hardcodeado

- **Prompts del guión**: `prompts/guion_system_prompt.txt` y
  `guion_user_prompt_template.txt`, referenciados desde
  `settings_guion.json` (`system_prompt_path`, `user_prompt_template_path`).
- **Prompt de música generado desde el guión**: como pediste explícitamente,
  el prompt de música ya no es un texto fijo. `settings_musica.json` define
  `prompt_generation_mode`:
  - `"template"` (default): rellena `prompts/musica_prompt_template.txt` con
    `nicho`, `tono`, `tema_del_video` y `audiencia` del guión. Determinista,
    sin costo extra de VRAM.
  - `"llm"`: le pide al propio modelo de guión (cargándolo brevemente, bajo el
    mismo `gpu_lock`) que redacte un prompt musical a medida usando
    `prompts/musica_llm_system_prompt.txt`. Más rico, pero implica una
    carga/descarga extra de VRAM -- pruébalo si el modo `template` no te
    convence del todo.
- **Rutas y modelos**: `model_id` de cada módulo (guión, imágenes, audio,
  música), rutas de voces, rutas de config -- todo en los `settings_*.json`,
  nada en el código Python.

## Instalación y ejecución

### Con Docker (recomendado)

```bash
# 1. Coloca tus voces de referencia (ver voices/README.md)
#    voices/female_es.wav + voices/female_es.txt
#    voices/male_es.wav   + voices/male_es.txt

docker compose up --build
```

Swagger UI: `http://localhost:8000/docs`

`config/`, `prompts/` y `voices/` están montados como volúmenes -- puedes
editarlos sin reconstruir la imagen (los settings se releen por petición; los
prompts se cachean en memoria, así que si editas un `.txt` de `prompts/`
reinicia el contenedor con `docker compose restart`).

### Sin Docker (venv local)

```bash
python3.11 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
pip install -r requirements.txt

# IMPORTANTE, en este orden exacto:
# 1) transformers trae un chequeo de versión que exige huggingface_hub<1.0,
#    pero diffusers (paso 3) necesita huggingface_hub>=1.23,<2.0 -- y esa
#    exigencia de transformers es solo una validación desactualizada, no una
#    incompatibilidad real para lo que usa este motor (issue abierto en
#    huggingface/transformers #42670). Este script le quita ese techo:
python scripts/patch_transformers_hub_pin.py

# 2) instala diffusers desde git (AceStepPipeline para música aún no está en
#    un release estable de PyPI; esta misma instalación cubre también
#    SDXL-Turbo para imágenes)
pip install git+https://github.com/huggingface/diffusers.git

# 3) fija la versión de huggingface_hub que diffusers necesita -- ya no hay
#    conflicto con transformers porque se parchó en el paso 1
pip install "huggingface_hub>=1.23.0,<2.0"

# 4) configura tu clave de la API de Gemini (backend del módulo de guión --
#    ver más abajo, sección "Backend de guión: Gemini vía LangChain")
#    copia .env.example a .env y pon tu clave real ahí (nunca en un archivo versionado)

# Además necesitas instalados en el sistema: ffmpeg, sox
# (Windows: instala ffmpeg y sox y agrégalos al PATH, o usa
#  `conda install -c conda-forge sox` dentro del mismo entorno)

uvicorn app.main:app --reload
```

> ⚠️ **Cada vez que corras `pip install -r requirements.txt` de nuevo**
> (para agregar una dependencia nueva, actualizar algo, etc.), los pasos 1 y
> 3 de arriba se pueden deshacer sin avisar -- `pip` puede reinstalar una
> versión de `huggingface_hub` incompatible con `diffusers` al resolver las
> demás dependencias. Síntoma real confirmado: el módulo de imágenes
> revienta con `ImportError: cannot import name 'get_cached_repo_tree' from
> 'huggingface_hub'`. Corre esto DESPUÉS de cualquier reinstalación de
> `requirements.txt`, sin excepción -- combina los pasos 1 y 3 en un solo
> comando:
> ```
> python scripts/fix_huggingface_hub_version.py
> ```
> Es idempotente y seguro de correr las veces que haga falta -- si ya está
> todo bien, no rompe nada.

## Por qué Python 3.11 (y no 3.13) para todo el motor

El agente de audio original (`qwen-tts` / Qwen3-TTS) estaba fijado en Python
3.11 porque es la versión que usa la guía oficial de Qwen3-TTS y sobre la que
ya tenías un entorno conda probado; los demás agentes usaban 3.13 porque para
Python 3.13 conviene dejar que pip resuelva versiones recientes. Al unificar
en un solo proceso, **todos los módulos deben compartir el mismo intérprete**,
así que se eligió 3.11: es la restricción más estricta de las seis (qwen-tts)
y una base más probada para el resto del stack de ML (bitsandbytes, diffusers)
que 3.13, que aún es reciente para ese ecosistema. Si en el futuro confirmas
que todo el stack funciona igual de bien en 3.13, se puede migrar sin tocar la
lógica de negocio.

## Sobre `model_id`: ruta local vs. repo de Hugging Face

`config/settings_<módulo>.json` tiene una llave `model_id` para guión,
imágenes, audio y música. Hay dos formas válidas de usarla, y **no se mezclan
automáticamente entre sí**:

**A) `model_id` = repo de Hugging Face (recomendado, con descarga automática)**
```json
"model_id": "Qwen/Qwen2.5-7B-Instruct"
```
El motor descarga el modelo la primera vez y lo reutiliza del cache en las
siguientes corridas -- sin que tengas que gestionar carpetas tú mismo. Si
quieres que ese cache viva en otra unidad de disco (ej. porque `C:` tiene poco
espacio), usa `hf_cache_dir` en `settings_general.json`:
```json
{
  "hf_cache_dir": "D:/modelos-ia"
}
```
Esto fija la variable de entorno `HF_HOME` al arrancar el motor (una sola vez,
para los 4 módulos que usan modelos de IA), sin tocar `model_id`. Sigue
siendo descarga automática, solo cambia dónde se guarda.

**B) `model_id` = ruta local a una carpeta ya descargada (sin red)**
```json
"model_id": "D:/modelos-ia/mi-copia-de-qwen2.5-7b"
```
Úsalo solo si esa carpeta **ya existe y contiene los archivos del modelo**
(`config.json`, tokenizer, pesos `.safetensors`) en formato "plano" de
Hugging Face -- descárgala así con:
```bash
huggingface-cli download Qwen/Qwen2.5-7B-Instruct --local-dir D:/modelos-ia/mi-copia-de-qwen2.5-7b
```

**⚠️ Lo que NO funciona:** poner una ruta local en `model_id` esperando que se
descargue ahí si no existe. `from_pretrained` no tiene ese fallback: si la
ruta no existe en disco, interpreta el string como un `repo_id` de Hugging
Face Hub (`"namespace/nombre"`), y una ruta de Windows con varias `/` no es un
`repo_id` válido -- vas a ver un error como:
```
huggingface_hub.errors.HFValidationError: Repo id must be in the form 'repo_name' or 'namespace/repo_name': 'D:/modelos-ia/Qwen/Qwen2.5-7B-Instruct'
```
Si borraste una carpeta local para forzar una nueva descarga, la solución es
volver a poner el `repo_id` de Hugging Face en `model_id` (opción A) -- eso sí
vuelve a descargar automáticamente.

## `diffusers` desde git y el conflicto de versión con `huggingface_hub`

Como `AceStepPipeline` (música) todavía no está en un release estable de
`diffusers`, este motor instala `diffusers` desde `git main`. Esa rama de
desarrollo ya requiere `huggingface_hub>=1.23,<2.0` en su módulo base
`pipeline_utils.py` (del que heredan **todos** sus pipelines, no solo los
nuevos) -- mientras que `transformers` (guión) trae un chequeo interno que
exige `huggingface_hub<1.0` al importar.

Ese límite de `transformers` es una validación de versión desactualizada, no
una incompatibilidad real conocida para las funciones que usa este motor
(`AutoTokenizer`, `AutoModelForCausalLM`, `BitsAndBytesConfig`) -- la propia
comunidad de `transformers` está pidiendo que se relaje (issue
`huggingface/transformers#42670`, sin resolver a la fecha). Por eso el motor
usa `scripts/patch_transformers_hub_pin.py` para quitarle ese techo al
paquete instalado, y así todo el proceso (guión + imágenes + música) puede
compartir **una sola** versión de `huggingface_hub` (`>=1.23,<2.0`), que es
la que `diffusers` realmente necesita.

Esta secuencia ya está automatizada en el `Dockerfile`. Si instalas sin
Docker, debes correr el script en el orden exacto que indica la sección de
instalación más arriba.

Si en algún momento ves un error de `huggingface_hub` que **no** sea un
`ImportError` de versión al arrancar (por ejemplo, un `AttributeError` porque
una función específica cambió de nombre en la v1), avísame -- ahí sí
tocaría buscar un commit específico de `diffusers` en vez de este parche.



## Bug conocido de `transformers`: `additional_chat_templates`

Al cargar cualquier tokenizer con `AutoTokenizer.from_pretrained(...)`,
`transformers` revisa si el repo del modelo tiene una carpeta opcional
`additional_chat_templates/` con plantillas de chat extra. La inmensa
mayoría de los modelos (incluido `Qwen/Qwen2.5-7B-Instruct`) no la tiene, el
Hub responde 404, y eso debería tratarse como "sin plantillas extra" -- pero
en las versiones actuales de `transformers` ese 404 se propaga como
`huggingface_hub.errors.RemoteEntryNotFoundError` y tumba toda la carga del
guión. Es un **bug general y conocido de `transformers`**
(`huggingface/transformers#41813`, sin resolver a la fecha) -- no es
específico de este proyecto, ni causado por el parche de `huggingface_hub`
de la sección anterior; hay reportes idénticos con Llama-3.2 y otros modelos
Qwen, incluso con versiones de `huggingface_hub` distintas a la que usa este
motor.

El motor lo resuelve con `app/core/hf_compat.py`: envuelve en tiempo de
ejecución la función interna de `transformers` que hace esa revisión, para
que cualquier fallo ahí se trate como "no hay plantillas extra" (lista
vacía) en vez de interrumpir la generación del guión. Se activa
automáticamente al importar el módulo de guión -- no requiere ningún paso
manual, a diferencia de `scripts/patch_transformers_hub_pin.py` (ese sí
edita un archivo instalado; este vive en el código del propio motor y se
re-aplica solo cada vez que arranca `uvicorn`).

## Controlando la duración real del guión

Un LLM puede "decidir" que el JSON ya está completo y parar de generar mucho
antes de alcanzar la duración que pediste, aunque el prompt le indique
explícitamente cuántos minutos quieres -- no hay garantía automática de que
respete un conteo de palabras solo por pedírselo en texto.

**Por qué NO sirve aquí la sección "Processing Long Texts" / YaRN de la
tarjeta de Qwen2.5-7B-Instruct en Hugging Face**: ese `rope_scaling`
(YaRN) extiende cuánto texto de **entrada** puede procesar el modelo (más de
32,768 tokens de *input*, para casos como resumir documentos larguísimos) --
no tiene ningún efecto sobre cuánto texto puede **generar** como salida. De
hecho, la propia tarjeta del modelo aclara que ya *"can generate up to 8K
tokens"* sin necesidad de YaRN -- ese es justo el límite que ya usa
`max_new_tokens_cap` en `settings_guion.json`. El "problema" no es una
limitación técnica del modelo, es que decide parar antes por su cuenta -- lo
que se ataca con los mecanismos de abajo, no con configuración de contexto.

**Primer intento (que probamos): forzar `min_new_tokens` para que el modelo
no pueda parar antes de cierto número de tokens.** No funcionó de forma
confiable en la práctica: forzar más tokens no garantiza que esos tokens
terminen siendo narración útil dentro del JSON -- el modelo, al ser obligado
a seguir generando después de su punto natural de cierre, tiende a gastar
esos tokens extra en relleno o repetición *después* de cerrar el JSON (que el
motor descarta al extraer el bloque `{...}`), en vez de escribir más
contenido dentro de él. Reintentar desde cero con un recordatorio de longitud
tampoco ayudaba de forma consistente (309 → 454 → 333 palabras en pruebas
reales, sin tendencia a mejorar).

**Enfoque actual: extensión por rondas.** En vez de pedirle al modelo todo el
guión completo de una sola vez y forzarlo a alargarse, `app/modules/guion/service.py`
separa el proceso en dos fases:

1. **Generación base** (`_generate_json`): una pasada normal que genera
   título, hook, escenas y cta -- sin presión de longitud forzada (ya no usa
   `min_new_tokens` aquí). Solo reintenta si el JSON sale malformado
   (`max_json_retries`).
2. **Extensión** (`_extend_script`): si el guión quedó corto (por debajo de
   `target_words * min_word_ratio_accept`, 70% por defecto), el motor le
   muestra al modelo el guión que ya escribió (como turno de "assistant" en la
   conversación) y le pide explícitamente **continuar la historia con escenas
   nuevas** -- no reescribir todo desde cero. Esto es una tarea mucho más
   fácil y confiable para el modelo que "planear un guión largo completo de
   una vez": cada ronda simplemente sigue la trama existente. Se repite hasta
   `max_extend_rounds` veces (5 por defecto) o hasta alcanzar el objetivo, lo
   que ocurra primero -- y nunca se descarta contenido ya generado, aunque una
   ronda falle o no aporte nada nuevo.

Ambas fases siguen usando `min_new_tokens` (ahora calculado sobre las
palabras que *faltan* en cada ronda de extensión, no sobre el total) como
apoyo técnico adicional, pero ya no es el mecanismo principal.

Además, `prompts/guion_user_prompt_template.txt` calcula y muestra un número
mínimo de escenas (`min_scenes`, derivado de la duración objetivo y de
`scene_duration_seconds_min/max`) y refuerza explícitamente el objetivo de
palabras como "no negociable" -- esto ayuda a que la primera pasada ya salga
más cerca del objetivo, reduciendo cuántas rondas de extensión hacen falta.

**Extracción de JSON robusta ante relleno.** Cuando el modelo genera texto
extra después de cerrar el JSON válido (algo más probable cuanto más se le
empuja a seguir generando), ese texto extra a veces también contiene llaves
-- por ejemplo comentarios tipo "espero que te sirva {avísame si necesitas
algo más}". Extraer con una regex codiciosa (de la primera '{' a la última
'}' de todo el texto) agarra ese relleno también, y `json.loads` revienta con
`Extra data`. `_extract_json` ya no usa esa regex: cuenta profundidad de
llaves carácter por carácter (respetando comillas, para no contar llaves
dentro de un string) y se detiene apenas el primer objeto de nivel superior
cierra, ignorando todo lo que venga después.

**Si usas tu propio `system_prompt` custom** (como el de 8 bloques que
compartiste): dale la misma prioridad ahí. Los prompts de sistema pesan más
en el seguimiento de instrucciones que el prompt de usuario, así que agregar
una línea como *"La narración total debe sumar aproximadamente el número de
palabras indicado en la duración objetivo -- no entregues un resumen corto ni
un esbozo; expande cada bloque con desarrollo real"* ayuda a que la primera
pasada ya salga mejor, dejando la extensión por rondas como una red de
seguridad en vez del mecanismo principal.

Si los guiones te siguen quedando cortos de forma consistente incluso tras
las rondas de extensión, revisa los JSON de debug
(`output/_debug/<run_id>/guion.json`) para ver en qué ronda se estancó, y
ajusta `max_extend_rounds` (más rondas) o `min_word_ratio_accept` (umbral más
permisivo) en `settings_guion.json`.

**Cada ronda de extensión pide un tamaño acotado** (`max_words_per_extend_round`,
500 palabras por defecto), no todo lo que falte de una sola vez -- si faltan
1200 palabras, se piden en 3 rondas de ~400-500 en vez de una sola llamada
enorme. Esto mantiene la huella de VRAM de cada llamada a `generate()`
predecible, en vez de crecer sin límite cuanto más corto haya salido el
guión base.

**Si tu `system_prompt` describe una estructura de bloques narrativos**
(gancho, desarrollo, cierre, etc. con marcas de tiempo) en vez de hablar de
"escenas": el modelo puede confundir "un bloque = una escena" y comprimir
todo un bloque de desarrollo en una sola oración corta -- que es
consistente con guiones que salen con muy pocas palabras por escena. El
`user_prompt_template.txt` ahora aclara explícitamente que cada escena es un
segmento corto (con un rango de palabras calculado a partir de
`scene_duration_seconds_min/max` y `words_per_minute_es`) y que un bloque
narrativo grande debe repartirse en varias escenas encadenadas. Si usas un
`system_prompt` propio con esa estructura de bloques, vale la pena agregar
ahí también una línea equivalente (ej. *"Cada bloque debe desarrollarse en
varias escenas cortas, no en una sola"*), ya que el prompt de sistema pesa
más en el seguimiento de instrucciones.

## Mitigación de `CUDA out of memory` en sesiones largas de guión

Con varias rondas de extensión dentro de la misma carga de modelo (varias
llamadas a `generate()` seguidas), la memoria reservada por PyTorch puede
fragmentarse y terminar en un `CUDA out of memory` aunque cada llamada
individual quepa perfectamente en la VRAM disponible. Mitigaciones aplicadas,
en orden de cuánto ayudan en la práctica (confirmado con pruebas reales en
Windows + RTX 5050 de 8GB):

1. **Contexto acotado por ronda** (la que más importa): cada ronda de
   extensión ya NO manda el guión completo acumulado como contexto -- solo el
   hook + las últimas `extend_context_scenes` escenas (4 por defecto). Antes,
   el contexto de entrada crecía sin límite en cada ronda (ronda 1 con ~200
   palabras de contexto, ronda 4 con 1000+), inflando la memoria reservada
   para el KV-cache de `generate()` cada vez más.
2. **Rondas más chicas**: `max_words_per_extend_round` bajó de 500 a 300 --
   cada llamada a `generate()` pide y produce menos de una vez, con una
   huella de VRAM más predecible.
3. `app/modules/guion/service.py` libera caché de CUDA (`torch.cuda.empty_cache()`)
   después de CADA llamada a `generate()`, no solo al final de toda la sesión.
4. `app/main.py` fija `PYTORCH_CUDA_ALLOC_CONF` al arrancar (antes de que se
   inicialice CUDA) -- **importante**: `expandable_segments:True` (la opción
   que PyTorch recomienda en su propio mensaje de error) **no está soportada
   en Windows** -- confirmado con el warning `expandable_segments not
   supported on this platform` en pruebas reales. En Windows el motor usa en
   cambio `max_split_size_mb:128`, la variante del allocator "clásico" que sí
   funciona ahí (menos efectiva que expandable_segments, pero mejor que nada).

Si el OOM persiste después de esto, es probable que ya no sea fragmentación
sino falta real de VRAM para tu duración objetivo -- baja
`max_words_per_extend_round` aún más, o `max_new_tokens_cap`.

**Nota sobre la velocidad de música tras un OOM en la misma corrida**: si
`AceStepPipeline` (que usa `enable_model_cpu_offload()`) se vuelve
extremadamente lento (minutos por paso de inferencia en vez de segundos) en
una corrida donde el guión tuvo un OOM antes, es probable que sea la misma
fragmentación de VRAM forzando intercambios constantes de pesos entre CPU y
GPU. Si evitar el OOM del guión (con los cambios de arriba) no resuelve
también la lentitud de música, es un problema aparte a investigar.

## Bug de `AceStepPipeline` con duraciones fraccionarias (música)

`AceStepPipeline` (instalado desde git, ver más arriba) puede fallar con
`RuntimeError: Sizes of tensors must match...` cuando se le pide una
duración de audio no entera (ej. 162.5 segundos) -- un problema de redondeo
interno del pipeline al convertir segundos a frames de latente, fuera de
nuestro control. Dos cosas:

1. Se corrigió un cálculo en `app/modules/musica/service.py` que sumaba
   `crossfade_seconds` incluso al primer fragmento de música (que no tiene
   fragmento anterior con el que cruzar), generando duraciones fraccionarias
   innecesarias.
2. Como red de seguridad adicional, `_generate_chunk` ahora detecta ese
   error específico y reintenta automáticamente con la duración redondeada a
   segundos enteros.

## Idioma de `visual_description` (siempre inglés, aunque la narración no lo sea)

Los modelos de generación de imágenes (SDXL-Turbo incluido) entienden mucho
mejor prompts en inglés, incluso cuando el resto del guión está en español u
otro idioma. `prompts/guion_user_prompt_template.txt` ahora deja esto como
regla explícita y no negociable, con un ejemplo concreto (narración en
español -> `visual_description` en inglés) -- antes solo estaba en nuestro
`prompts/guion_system_prompt.txt` por defecto, así que si usas un
`system_prompt` propio que no lo mencione, el modelo puede terminar
generando las descripciones visuales en el mismo idioma que la narración.

Como diagnóstico adicional (no bloquea nada, solo avisa),
`app/modules/guion/service.py` revisa cada `visual_description` generado en
busca de caracteres específicos del español (`á é í ó ú ñ ¿ ¡`) y deja un
`WARNING` en el log con qué escenas quedaron marcadas -- útil para detectar
el problema sin tener que revisar manualmente el JSON de debug cada vez.

**Si usas tu propio `system_prompt`** (como el de 8 bloques): agrega ahí
también una línea explícita, ej. *"El campo visual_description SIEMPRE debe
estar en inglés, sin importar el idioma de la narración"* -- en tu
`FORMATO DE ENTREGA` actual solo dice `visual_description:str` sin
especificar idioma, que es la causa más probable de que el modelo lo haya
generado en español.

## CLI: correr cada módulo por separado, sin levantar el servidor

### Bug real: `cli/audio.py` revivía el bug de `additional_chat_templates`

Confirmado en una corrida real: `cli/audio.py` reventó con el mismo error
de `huggingface_hub.errors.RemoteEntryNotFoundError` /
`additional_chat_templates does not exist on "main"` que ya habíamos resuelto
hace mucho (`huggingface/transformers#41813`, ver
`app/core/hf_compat.py`). Causa: ese parche se aplicaba una sola vez, al
arrancar `app/main.py` (el servidor) -- pero los scripts de `cli/` NUNCA
importan `app/main.py` (solo los módulos puntuales que necesitan, ej.
`app.modules.audio.service`), así que el parche nunca se activaba al correr
por CLI.

**Arreglo**: `cli/_common.py:add_project_root_to_syspath()` -- la función
que TODOS los scripts de `cli/` ya llamaban al principio, antes de importar
cualquier cosa de `app.*` -- ahora también aplica `hf_compat.apply()` ahí
mismo. Queda centralizado: los 6 scripts quedan protegidos automáticamente
sin tener que repetir la llamada en cada uno, y sin importar qué módulo en
particular termine tocando `transformers` por dentro.

Además de la API (`/generar-video` para el pipeline completo, o los
endpoints sueltos de cada módulo desde Swagger), cada módulo tiene un script
independiente en `cli/` para correrlo directo desde la terminal, sin
levantar `uvicorn`. Útil para depurar un solo paso (ej. regenerar solo las
imágenes de un guion que ya tienes) o para editar un JSON intermedio a mano
antes de pasarlo al siguiente paso.

```powershell
python cli/guion.py solicitud.json -o mi_video/
python cli/imagenes.py mi_video/guion.json -o mi_video/
python cli/audio.py mi_video/guion.json -o mi_video/
python cli/subtitulos.py mi_video/guion.json mi_video/audio.json -o mi_video/
python cli/musica.py solicitud.json mi_video/audio.json -o mi_video/
python cli/edicion.py mi_video/imagenes.json mi_video/audio.json --subtitulos mi_video/subtitulos.json --musica mi_video/musica.json -o mi_video/
```

Cada script:
- Usa `config/settings_<modulo>.json` tal cual está -- no hay parámetros de
  generación por línea de comandos, todo lo que no es contenido del video
  vive en esos archivos, igual que en la API.
- Escribe el JSON de salida + los archivos multimedia decodificados
  (imágenes/audio/música/video) en `--output-dir` (por defecto `output_cli/`),
  **siempre** -- a diferencia del guardado de debug del servidor (gateado
  por `debug_mode` en `settings_general.json`), correr un script por CLI ya
  es una acción explícita pidiendo ese archivo.
- Reutiliza el MISMO mapeo de JSON entre módulos que usa
  `app/orchestrator.py` internamente (`_guion_dict_to_imagenes_request`,
  etc.) -- no hay lógica de negocio duplicada entre la API y el CLI.

**Notas por script**:
- `cli/audio.py` y `cli/imagenes.py` reciben `guion.json` completo (ignoran
  los campos que no usan).
- `cli/subtitulos.py` necesita `guion.json` (texto) + `audio.json`
  (duraciones reales) -- igual que el endpoint suelto de subtítulos.
- `cli/musica.py` necesita `solicitud.json` (el JSON original de
  nicho/tono/tema/audiencia -- esos campos NO están en `guion.json`, la
  respuesta del guión no los repite) + `audio.json` (duraciones).
- `cli/edicion.py` es el único con dependencias opcionales: `--subtitulos` y
  `--musica` se pueden omitir (un video sin subtítulos quemados o sin música
  de fondo es válido), `imagenes`/`audio` son siempre obligatorios.

## Bug real: imágenes adelantándose a la narración (offset de `xfade` mal calculado)

Reportado por el usuario: mientras la narración de una escena todavía se
estaba reproduciendo, la imagen ya saltaba a la siguiente escena -- y el
desfase se notaba más conforme avanzaba el video (se acumula).

**Causa**: `_build_video_filter_chain` (edición del video) usaba la fórmula
`offset = cumulative - i*t` para decidir cuándo arranca cada transición
`xfade` entre imágenes -- un patrón común en tutoriales de ffmpeg, pero
pensado para clips SIN el padding extra que este código sí le agrega a cada
imagen no-última (`render_duration = duración_real + t`, para que la
transición tenga margen sin robarle tiempo a la narración real). Esa
combinación (fórmula "estándar" + clips con padding) hacía que cada
transición arrancara antes de tiempo, y el error crece con cada escena
adicional -- confirmado con números concretos: para 3 escenas de 10s con
`t=0.7s`, la 2ª transición arrancaba en 18.6s cuando la narración real de
esa escena recién termina a los 20s.

**Arreglo**: se rederivó el offset desde la semántica real del filtro
`xfade` (el offset es relativo al timeline YA ACUMULADO del resultado
combinado hasta ese punto, que a su vez incluye el padding ya consumido por
transiciones anteriores -- no al timeline de audio crudo). Fórmula nueva:
cada transición arranca exactamente donde termina la narración REAL
(no el padding) de la escena anterior. Verificado con 5 escenas de 10s: los
offsets caen en 10.0s, 20.7s, 31.4s, 42.1s -- exactamente en el límite real
acumulado de cada escena (10, 20, 30, 40s) más el padding ya consumido por
cada transición previa (0.7s cada una).

**Efecto secundario que también se corrigió**: como las transiciones usan
padding en vez de robarle tiempo a las escenas, el video combinado real
termina siendo un poco MÁS LARGO que la suma cruda de las narraciones
(`+ max(n-2, 0) * t` -- ej. 0.7s extra por cada escena a partir de la
3ª). El límite final de duración (`-t` en el comando de `ffmpeg`) usaba la
suma cruda de las narraciones -- eso habría cortado ese excedente desde EL
FINAL del video, y como la última escena no lleva padding propio, el corte
le habría robado contenido real a la última escena. Ahora `-t` usa la
duración real del video combinado (con el padding contemplado), calculada
en el mismo lugar donde se arma la cadena de filtros, no recalculada aparte.

## `include_cta: false` en audio rompía subtítulos

`settings_audio.json` tiene `"include_cta": false/true` como preferencia de
estilo -- si es `false`, el CTA no se narra en voz (queda como cierre
mudo/solo visual, con el texto disponible igual en el guión). Bug real
confirmado: `subtitulos/service.py` armaba sus unidades (hook + escenas +
cta) SIEMPRE, sin importar si el audio del cta existía de verdad -- con
`include_cta: false`, el audio no genera un segmento "cta", subtítulos lo
pedía igual, y el pipeline completo fallaba con
`ValueError: Faltan duraciones de audio ... para: ['cta']`.

`edicion/video_builder.py` YA manejaba esto bien (arma sus unidades a
partir de los segmentos de audio que EXISTEN de verdad, no asumiendo que el
cta siempre está) -- `subtitulos/service.py` ahora sigue el mismo criterio:
el cta solo se agrega a las unidades de subtítulos si hay un segmento de
audio real para él. El hook y cada escena siguen siendo obligatorios (si
faltan, sigue siendo un bug real y se sigue detectando fuerte) -- solo el
cta pasó a ser condicional, igual que ya lo es en audio y en edición.

## Música: ciclar un clip corto en vez de generar la duración completa

Generar música para un video completo (ej. 10 min) implica varios
fragmentos encadenados vía `_generate_background_music` -- lento, sobre
todo en GPUs donde `enable_model_cpu_offload()` ya es lento de por sí (ver
más abajo). Alternativa: generar un **clip corto una sola vez** y dejar que
`ffmpeg` lo repita ("cicle") hasta cubrir la duración del video, truncando
la última repetición donde corresponda.

`settings_musica.json`:
```json
"loop_clip_duration_seconds": 30
```
`null` (por defecto) mantiene el comportamiento anterior (genera la
duración completa). Con un número, `musica/service.py` genera solo un clip
de esa duración (acotado a la duración del video si el video fuera más
corto que el clip pedido) -- reutiliza toda la lógica de generación
existente sin cambios, porque un clip corto es, en los hechos, un solo
fragmento sin necesidad de crossfade entre varios.

**El ciclado en sí lo hace `ffmpeg`, no Python**: `edicion/video_builder.py`
agrega `-stream_loop -1` a la entrada de música (repite el archivo
indefinidamente como entrada), combinado con el `-t <duración_total>` que
ya limitaba la salida -- la música se repite las veces que haga falta y se
corta exacto donde termina el video, sin necesidad de calcular
repeticiones a mano. Esto se aplica siempre (no solo cuando
`loop_clip_duration_seconds` está activo): si la música ya cubre toda la
duración del video, sencillamente nunca llega a repetirse una segunda vez,
así que no hace daño dejarlo siempre encendido.

Verificado con los números exactos del caso de uso real: video de 10 min +
clip de 30s -> se repite 20 veces exactas. Video de 5:16 (316s) + clip de
30s -> 10 repeticiones completas + 16s de la 11ª, truncada.

## `response.content` venía como lista de bloques, no como texto plano

La causa real detrás del error "`{` suelta" de la sección de abajo -- antes
de siquiera llegar a `_extract_json`, ya se estaba armando mal el texto de
entrada. Confirmado con el `.log` real guardado por `_save_raw_response_debug`
(ver la sección de abajo, que fue justo lo que permitió encontrar esto):
`response.content` de `gemini-3.6-flash` no vino como un string plano, sino
como una **lista de bloques**:
```python
[{'type': 'text', 'text': '{...el JSON real...}', 'extras': {'signature': '...'}}]
```
(`extras.signature` es metadata de verificación de contenido de Gemini, no
texto nuestro). El código anterior hacía `str(response.content)` cuando no
era un string -- eso convierte la lista/diccionario ENTERO a su
representación de Python (con corchetes, comillas simples, la firma
criptográfica larguísima y todo), no el texto real que vive adentro bajo la
clave `'text'` de cada bloque.

**Arreglo**: `_extract_text_from_content()` maneja ambos casos -- si
`content` ya es un string, lo usa tal cual; si es una lista, concatena solo
el texto de los bloques `{'type': 'text', ...}`, ignorando cualquier otra
metadata. Probado con la estructura EXACTA de un log real (lista de un
bloque con `extras.signature`) -- extrae y parsea correctamente.

## `_extract_json` encontraba una `{` suelta antes del JSON real

Confirmado en una corrida real: Gemini generó la respuesta bien (185
tokens/segundo, sin error de conexión), pero `_extract_json` reventó con
`Expecting property name enclosed in double quotes: line 1 column 2` -- la
heurística anterior (tomar la PRIMERA `{` del texto) se topó con una llave
suelta perteneciente a texto explicativo antes del bloque JSON real (ej.
Gemini a veces antepone una breve introducción que por casualidad contiene
una llave), armando un fragmento corto y roto en vez del JSON completo.

**Dos arreglos**:

1. `_extract_json` ahora prueba **varios puntos de inicio**, no solo el
   primero -- los candidatos se restringen a `{` seguida (tras espacio en
   blanco opcional) de una comilla doble (`\{\s*"`), una señal mucho más
   confiable de "acá empieza un objeto JSON real con claves string" que
   cualquier `{` suelta. Si el primer candidato no da un JSON válido, prueba
   el siguiente. Probado con el caso exacto del error real (`{x}` como decoy
   antes del JSON) -- se recupera correctamente.
2. **La respuesta cruda de Gemini se guarda siempre** en
   `output/_debug/gemini_raw/gemini_response_<timestamp>.log`, ANTES de
   intentar extraer el JSON -- no depende de `debug_mode` en
   `settings_general.json` (es diagnóstico de la conexión con el modelo, no
   el guardado opcional de resultados). El archivo existe incluso si la
   extracción falla, que es justo cuando más hace falta para ver qué
   devolvió el modelo literalmente.

## Reestructuración: sin prompts en código, sin reintentos (API de pago)

Después de migrar a Gemini, `app/modules/guion/service.py` se reescribió
por completo con dos reglas estrictas:

1. **Ningún texto de instrucción para el modelo vive en el código Python.**
   Antes, `_extend_script` (rondas de extensión) y la retroalimentación de
   reintentos armaban prompts completos con f-strings directamente en el
   `.py` -- funcional, pero significa que para ajustar cómo se le habla al
   modelo había que tocar código, no solo los archivos de `prompts/`. Ahora
   los ÚNICOS dos textos que se le mandan al modelo son
   `prompts/guion_system_prompt.txt` y `prompts/guion_user_prompt_template.txt`,
   archivos externos editables sin tocar Python. Lo único que hace el código
   con esos archivos es sustituir marcadores `{nombre}` por números
   calculados (`_fill_template`) -- eso es relleno de datos, no autoría de
   prompt.
2. **Una sola llamada al modelo por guión, sin excepciones.** Se eliminaron
   por completo: el bucle de reintentos de `_generate_json` (antes hasta 4
   intentos), y `_extend_script` (rondas de extensión que volvían a llamar
   al modelo repetidamente si el guion salía corto). Gemini es una API de
   pago -- cada llamada adicional consume cuota/dinero real, y reintentar
   automáticamente puede agotar el límite diario de tokens sin que el
   usuario se entere hasta que ya pasó. Si la respuesta no es un JSON válido
   y completo, se levanta `LLMGenerationError` de inmediato y el pipeline se
   detiene ahí (`router.py` responde 502) -- no hay corrección automática
   silenciosa. Probado: un caso de JSON inválido confirma exactamente 1
   llamada al modelo antes de fallar.

Lo que SÍ se mantiene (porque no llama al modelo, es solo post-procesamiento
local sobre la respuesta ya recibida): extracción robusta de JSON
(`_extract_json`, tolera el envoltorio markdown que usa Gemini), validación
estructural (`_validate_base_script`), recalibración de duración por escena
según la narración real (`_recalibrate_scene_durations`), y los
diagnósticos informativos (`_check_visual_descriptions_english`,
`_check_redundant_cta_in_scenes` -- solo escriben un `WARNING` en el log
para que el usuario revise, nunca vuelven a llamar al modelo).

`settings_guion.json` se simplificó en consecuencia -- ya no existen
`max_json_retries`, `min_word_ratio_accept`, `enable_scene_extension`,
`max_extend_rounds_hard_cap`, `max_words_per_extend_round`,
`extend_context_scenes` (todos relacionados con reintentos/extensión que ya
no existen).

**Si el guion sale corto o con algún problema de calidad**: ya no hay una
segunda llamada automática que lo arregle -- el ajuste tiene que venir de
mejorar `prompts/guion_system_prompt.txt` / `guion_user_prompt_template.txt`
directamente (el usuario reportó haber probado el mismo tipo de instrucción
directamente en el chat de Gemini con buen resultado, lo cual sugiere que el
modelo en sí es capaz -- el ajuste fino de prompt es la palanca correcta,
no reintentos de código).

## Backend de guión: Gemini vía LangChain (reemplaza `llama-server.exe`)

**Resumen de la decisión**: el módulo de guión dejó de usar un modelo local
(`llama-server.exe` / `llama.cpp`) y pasó a usar la **API de Gemini**
(Google), conectada vía **LangChain** (`langchain-google-genai`). Ya no hay
VRAM, proceso local, ni GPU involucrados para este módulo -- imágenes,
audio y música siguen 100% locales, sin cambios.

### Por qué

Decisión del usuario, no un problema técnico como los cambios anteriores --
usar la capacidad de un modelo en la nube (mayor y más capaz que el 7B
local) en vez de seguir peleando con las limitaciones de hardware/modelo
local documentadas en las secciones de abajo.

### Instalación

```powershell
pip install -r requirements.txt
```
(ya incluye `langchain-core`, `langchain-google-genai`, `python-dotenv`)

### Configura tu clave de API

1. Consigue una clave en https://aistudio.google.com/apikey
2. Copia `.env.example` a `.env` (en la raíz del proyecto) y pon tu clave:
   ```
   GEMINI_API_KEY=tu_clave_aqui
   ```
3. `.env` ya está en `.gitignore` -- nunca se sube a ningún repositorio.
   **Nunca** pegues tu clave directamente en `settings_guion.json` ni en
   ningún archivo versionado.

### Qué cambió en `settings_guion.json`

```json
{
  "gemini_model": "gemini-3.6-flash",
  "max_output_tokens": 8192,
  "request_timeout_seconds": 300,
  "enable_scene_extension": false
}
```

- `gemini_model`: el modelo de Gemini a usar (confirmado como modelo real y
  vigente al momento de este cambio -- si tu clave no tiene acceso a este
  modelo específico, cámbialo por el que sí tengas habilitado).
- Ya NO existen: `llama_server_*`, `n_gpu_layers`, `n_ctx`, `n_batch`,
  `temperature_base`, `temperature_step_per_retry`, `top_p`,
  `repetition_penalty`, `generation_seconds_per_1k_tokens`,
  `generation_warmup_margin_seconds`, `max_generation_seconds_ceiling`,
  `max_new_tokens_cap/margin` -- ninguno aplica a una API en la nube.
- **`temperature`/`top_p`/`top_k` deprecados en `gemini-3.6-flash`**: la API
  los ignora si se mandan -- por eso los reintentos (`_generate_json`) ya no
  varían la temperatura entre intentos como antes; la única diferencia
  entre un intento y el siguiente es la retroalimentación del error (ver
  más abajo, "El modelo 'hace trampa'...").
- `enable_scene_extension` sigue en `false` por defecto (decisión previa del
  usuario) -- con un modelo más capaz en la nube, es más probable que ni
  haga falta activarlo, pero la opción sigue ahí si el guion sale corto.

### Filtros de seguridad de Gemini (importante para contenido de terror/misterio)

Gemini bloquea/censura por defecto contenido que considere dañino (violencia,
etc.), incluso ficticio -- para un canal de terror narrado, eso puede
bloquear generaciones legítimas. `load_model()` baja explícitamente esos
umbrales a `BLOCK_NONE` en las 4 categorías principales
(`HARM_CATEGORY_DANGEROUS_CONTENT`, `HARM_CATEGORY_HATE_SPEECH`,
`HARM_CATEGORY_HARASSMENT`, `HARM_CATEGORY_SEXUALLY_EXPLICIT`). Esto no
desactiva TODOS los filtros de Google -- hay una capa adicional a nivel de
cuenta/API que no se puede controlar por código. Si ves respuestas vacías o
bloqueadas sin una excepción clara de nuestro lado, revisa primero si es un
bloqueo de seguridad de Gemini (suele venir en `response.prompt_feedback` o
similar -- si esto pasa seguido, es un buen próximo paso a investigar).

### Qué NO cambió

- La interfaz pública del módulo (`load_model`, `unload_model`,
  `generate_script`, `generate_plain_text`) es idéntica -- el módulo de
  música (modo `"llm"`) y el orquestador siguen funcionando sin cambios de
  su lado.
- Toda la lógica de negocio (extracción de JSON robusta ante relleno o
  markdown, validación estructural, recalibración de duración por escena,
  extensión opcional por rondas, diagnósticos de inglés/CTA repetido,
  `style_prompt` dinámico) se mantiene igual.
- `app/modules/guion/router.py` y `app/orchestrator.py` ya NO envuelven la
  llamada al guión en `gpu_lock` -- no hay GPU local involucrada, así que ya
  no aplica (antes sí, con el modelo local).

### Costos y límites de uso

Con facturación activada en tu cuenta de Google AI, los límites son más
altos que el nivel gratuito, pero las llamadas a la API siguen consumiendo
cuota/costo real por token -- los reintentos (`max_json_retries`) y las
rondas de extensión (si las activas) multiplican las llamadas. Vale la pena
revisar tu panel de facturación de Google AI Studio / Cloud después de las
primeras corridas para confirmar que el costo por video sea el esperado.

## Estilo de imágenes dinámico, por video (según nicho/tono)

`GuionResponse` ahora incluye `style_prompt` -- un estilo visual (en inglés,
ej. "gritty found-footage documentary style, handheld camera...") generado
por el propio LLM según el nicho/tono/tema de CADA video, en vez del valor
fijo único de `settings_imagenes.json["style_prompt"]`. Esta función ya
existía en una versión anterior del proyecto y se perdió durante las
reescrituras completas del backend de guión (transformers -> llama.cpp ->
llama-server) -- quedó reimplementada:

- `app/modules/guion/models.py`: `GuionResponse.style_prompt: str`.
- `app/modules/imagenes/models.py`: `ImagenesRequest.style_images_prompt: str | None`.
- `app/orchestrator.py`: pasa `guion.style_prompt` al armar el request de imágenes.
- `app/modules/imagenes/service.py`: usa `req.style_images_prompt or settings["style_prompt"]` -- el de settings queda como respaldo si el guion no trae uno.
- `config/settings_guion.json`: `style_prompt_fallback` -- respaldo intermedio si el modelo omite el campo (antes de caer al de imágenes).

El `system_prompt`/`user_prompt_template` deben pedirle al modelo que
incluya `"style_prompt"` en el JSON de salida -- si tus prompts personalizados
no lo piden explícitamente, el modelo probablemente no lo va a generar
(cae al respaldo).

## Extensión por rondas ahora es opcional (`enable_scene_extension`)

A pedido explícito: preferir escenas largas y pocas, con todo el contenido
saliendo de una sola pasada (`system_prompt` + `user_prompt`), en vez de
completar automáticamente con más escenas cuando la pasada base queda
corta. `settings_guion.json` tiene `"enable_scene_extension": false` por
defecto ahora.

**Contraparte real, no cosmética**: la extensión por rondas se había
agregado justamente porque, en pruebas reales, el modelo de 7B en 4-bit no
lograba sostener escenas largas en una sola pasada con muchas escenas (ver
la sección de arriba, "Límite real de capacidad del modelo"). Con la
extensión desactivada, si el modelo no escribe suficiente contenido en esa
única pasada, **el video sale más corto que `duracion_objetivo`** -- no hay
red de seguridad que complete la diferencia. El log avisa explícitamente
cuando esto pasa (`word_count` final vs. objetivo). Si el video sale
sistemáticamente corto, las opciones son: reforzar aún más el prompt
(fewer/longer scenes, ejemplos concretos de longitud), o volver a activar
`enable_scene_extension: true`.

## Límite real de capacidad del modelo (no solo un problema de prompt) -- validar y reintentar no bastaba

Con la retroalimentación entre reintentos (ver más abajo, sección de
"hace trampa") en su lugar, se probó con un caso real completo: **4 de 4
intentos fallaron** igual, siempre con escenas de 20-40 palabras sin
importar la duración declarada -- incluso con el error exacto del intento
anterior explicado en el prompt del siguiente. Esto confirma que no es (solo)
un problema de instrucciones poco claras: el modelo (Qwen2.5-7B en 4-bit,
vía `Q4_K_M`) tiene una limitación real de capacidad para sostener 150-225
palabras por escena en 10+ escenas dentro de una sola respuesta larga. Más
reintentos no iban a arreglar eso -- solo producían fallos totales del
pipeline (el peor resultado posible, peor que escenas cortas).

**Cambio de estrategia: de "rechazar y reintentar" a "aceptar y
recalibrar".** `_validate_base_script` ya NO exige que las palabras de cada
escena correspondan a su duración declarada -- solo valida que la
estructura esté completa (campos presentes, no vacíos). Después de aceptar
el guion, `_recalibrate_scene_durations` ajusta la `estimated_duration_seconds`
de cada escena para que sea honesta con la narración que el modelo
REALMENTE escribió (duración = palabras reales / ritmo de habla) -- el video
sigue bien sincronizado, sin exigirle al modelo algo que no puede sostener
de forma confiable en una sola pasada.

Como consecuencia directa: si las escenas salen cortas, el total de
palabras recalculado también baja, lo cual dispara automáticamente **más
rondas de extensión** (que sí funcionan de forma confiable, agregando
escenas nuevas en tandas pequeñas) hasta alcanzar la duración total pedida
-- en vez de pocas escenas largas, el resultado son más escenas,
individualmente más cortas, que en conjunto sí llegan al objetivo. Es un
video con más cortes de imagen que el ideal original, pero es lo que el
modelo puede sostener de forma confiable hoy -- y llega a la duración
pedida, en vez de fallar el pipeline completo.

## El modelo "hace trampa" con la validación en vez de escribir más

Confirmado en pruebas reales, un patrón preocupante: al fallar la
validación de palabras/duración por escena, el siguiente intento (con el
prompt sin cambios, solo temperatura distinta) a veces "resuelve" el
problema reduciendo `estimated_duration_seconds` de TODAS las escenas al
mínimo permitido (ej. todas a 20s), en vez de escribir más narración. Es
decir: el modelo encuentra el camino más corto para que la validación exija
menos, no el camino de escribir un guion mejor.

**Nota**: la validación estricta que motivó este arreglo (rechazar y
reintentar si las palabras no correspondían a la duración) ya NO existe --
ver la sección de arriba, "Límite real de capacidad del modelo". Se deja
esta sección como referencia histórica de por qué la retroalimentación
entre intentos sigue siendo valiosa (ayuda a que el JSON malformado se
corrija en el siguiente intento), aunque ya no se use para exigir
proporción palabras/duración.

Dos arreglos:

1. **Retroalimentación real entre reintentos**: antes, cada intento fallido
   de `_generate_json` volvía a intentar con el prompt IDÉNTICO (solo
   cambiaba la temperatura) -- el modelo nunca se enteraba de qué había
   salido mal. Ahora, si un intento falla (por JSON malformado o campos
   incompletos), el siguiente incluye el mensaje de error exacto. Probado
   con un caso real: el intento 2 recibe el detalle completo del fallo del
   intento 1.
2. **Advertencia preventiva en `guion_system_prompt.txt`**: se mantiene la
   regla explícita contra reducir duraciones a un mínimo genérico -- sigue
   siendo buena práctica pedirlo, aunque ya no se rechace el guion si no se
   cumple del todo.

`max_json_retries` subió de 3 a 4 -- con reintentos informados (no una
repetición ciega), un intento extra tiene más probabilidad real de
funcionar.

## Escalando a videos largos (10, 20, 30+ minutos)

Este motor está pensado para videos largos de YouTube, no solo para el
ejemplo de 10 min de las pruebas -- pero varios límites estaban fijados
pensando en ese caso corto y no escalaban bien a duraciones mayores:

1. **Techo de duración**: `GuionRequest.duracion_minutos()` recortaba en
   silencio cualquier pedido por encima de 30 min. Se subió a 60 min (no es
   "el máximo recomendado", es solo un techo de seguridad generoso para
   evitar un valor absurdo por typo, ej. "1000 min").
2. **Rondas de extensión con techo fijo**: `max_extend_rounds` (antes un
   número fijo, ej. 5-6) limitaba cuánto podían agregar las rondas de
   extensión a un máximo constante (`rondas × max_words_per_extend_round`),
   sin importar la duración pedida. Para 10 min sobraba margen, pero para
   20-30 min, si la pasada base rendía poco, no había forma de recuperar la
   diferencia -- el guion se entregaba corto sin remedio. Ahora
   `max_extend_rounds` se calcula EN FUNCIÓN de `target_words`
   (`math.ceil(target_words / max_words_per_extend_round) + 2`, acotado por
   `max_extend_rounds_hard_cap` como techo de seguridad absoluto) -- cubre
   el peor caso (pasada base en 0 palabras) para cualquier duración, sin
   penalizar el caso típico (el bucle igual corta apenas se alcanza el
   objetivo, no gasta rondas de más si no hacen falta).
3. **`n_ctx` con poco margen**: con prompts más detallados (la versión
   optimizada para videos largos), el prompt de entrada + `max_new_tokens`
   al tope para 30 min se acercaba al límite de contexto configurado. Se
   subió `n_ctx` de 12288 a 16384 para dejar margen cómodo.

**Expectativa de tiempo realista para videos muy largos**: en el peor caso
(pasada base corta), un video de 30 min puede necesitar hasta ~17 rondas de
extensión -- a la velocidad real medida (~8-9 tokens/segundo con
`llama-server.exe`), eso son varios minutos adicionales solo para el guion,
sumados al resto del pipeline (imágenes, audio, música, edición). No es un
error si un video de 20-30 min tarda notablemente más que uno de 10 -- es
proporcional a cuánto contenido hay que generar.

## Escenas demasiado cortas pese a pedir un mínimo (evolucionó en 2 rondas)

Con `llama-server.exe` ya funcionando bien (varios tokens/segundo reales),
apareció un problema de calidad distinto: las escenas individuales salían
muy por debajo de lo pedido en el prompt -- pedir un mínimo en texto no
garantiza que el modelo lo respete, igual que pasaba con la longitud total
del guión (ver más abajo, "Controlando la duración real del guión").

**Intento 1: rango fijo de palabras por escena.** Se calculaba un rango
único (`min_words_per_scene`/`max_words_per_scene`) a partir de
`scene_duration_seconds_min/max` y se validaba TODA escena contra ese mismo
rango fijo. Se abandonó por dos motivos: (1) un rango fijo no deja espacio
para variedad real de ritmo -- un hook de 15s y una escena de desarrollo de
90s son igual de válidos, pero un rango fijo los trata igual; (2) al editar
el `system_prompt`/`user_prompt_template.txt` propios, es fácil terminar sin
usar los placeholders `{min_words_per_scene}`/`{max_words_per_scene}` que
Python rellena -- `.format()` no da error si el placeholder no aparece en la
plantilla, simplemente lo ignora en silencio, así que el refuerzo de
longitud puede dejar de llegarle al modelo sin que nadie se entere.

**Solución actual: validar cada escena contra SU PROPIA duración
declarada**, no contra un rango fijo global. `_scene_expected_words(duration,
words_per_minute_es)` calcula cuántas palabras debería tener una escena
según la `estimated_duration_seconds` que el propio modelo le asignó --
`_validate_base_script` compara la narración real de cada escena contra ese
cálculo dinámico (con tolerancia `min_scene_word_ratio_accept`, 0.6 por
defecto). Si el modelo declara una escena de 90s pero solo escribe 25
palabras, se detecta y rechaza sin importar qué rango fijo se hubiera
configurado -- y si declara una escena de 15s con 40 palabras (proporcional,
aunque "corta" en términos absolutos), pasa sin problema. Confirmado con
casos de prueba reales (escena de 40s con 25 palabras → rechazada; escena de
90s con 225 palabras → aceptada).

Las rondas de extensión (`_extend_script`) usan la misma fórmula dinámica,
con ejemplos numéricos concretos (60s → X palabras, 90s → Y palabras) en vez
de un rango fijo repetido sin contexto.

**Si reescribes tus propios prompts**: asegúrate de que
`guion_user_prompt_template.txt` siga usando los placeholders que
`build_prompts()` rellena (`{target_words}`, `{min_scenes}`,
`{words_per_minute_es}`, `{words_per_second}`, `{words_for_scene_min}`,
`{words_for_scene_max}`, `{words_for_60s}`, `{words_for_90s}`, `{scene_min}`,
`{scene_max}`, además de los datos del video: `{nicho}`, `{audiencia}`,
etc.) -- si tu plantilla no usa alguno, no pasa nada (se ignora), pero si
quieres que el modelo reciba los números calculados, tienen que aparecer en
el texto.

## Imágenes "repetidas" que en realidad son escenas genéricas

Revisando un video real con este problema, **no había ningún archivo de
imagen duplicado byte a byte** (confirmado por hash) -- el bug de
`scene_number` duplicado de una sección anterior sigue arreglado. Lo que se
percibía como "la misma imagen" eran escenas visual y temáticamente
parecidas (pasillo oscuro, figura fantasmal, casa vieja) generadas a partir
de `visual_description` genéricos, porque las narraciones de esas escenas
eran demasiado cortas y poco específicas para darle a SDXL-Turbo algo
distintivo que dibujar. El arreglo de longitud por escena de la sección de
arriba ataca esto también: escenas más largas y específicas producen
`visual_description` más específicos, y por lo tanto imágenes más variadas.

## Música con `enable_model_cpu_offload()` catastróficamente lenta

En una corrida real, música tardó **79 segundos por paso de inferencia**
(8 pasos = 10 minutos y medio) -- siendo un modelo "turbo" que debería
tardar unos pocos segundos por paso. Esto, no el guión, fue el verdadero
responsable de que el video completo tomara cerca de una hora. Sospecha
fundada: es el mismo problema de madurez de PyTorch/CUDA en GPUs Blackwell
que afectaba al guión, aquí manifestado como transferencias CPU↔GPU muy
lentas (`enable_model_cpu_offload()` mueve el modelo entre CPU y GPU en
cada paso) en vez de cómputo lento.

`settings_musica.json` ahora tiene `"use_cpu_offload": true/false`. Por
defecto sigue en `true` (más seguro en 8GB de VRAM -- el modelo en
`bfloat16` ya ocupa ~8GB solo en pesos). Vale la pena probar con `false`:
para cuando música se carga, imágenes y guión ya liberaron toda su VRAM
(cada módulo se descarga antes de que cargue el siguiente), así que puede
que el modelo quepa completo en GPU sin offload -- si no cabe, vas a ver un
`CUDA out of memory` claro (no un fallo silencioso), y ahí vuelves a
`true`.

## Historial: `llama-server.exe` (backend anterior, reemplazado por Gemini)

Las siguientes secciones (backend `llama-server.exe`, y todo lo relacionado
con `transformers`+`bitsandbytes` más abajo) documentan el camino de
diagnóstico y las dos arquitecturas de backend local que se probaron antes
de pasar a Gemini (ver arriba, "Backend de guión: Gemini vía LangChain",
que es la configuración ACTUAL). Se mantienen como referencia histórica --
útiles si en algún momento se quiere volver a un backend local (ej. por
costo, privacidad, o disponibilidad sin internet), pero **no reflejan la
configuración actual de `settings_guion.json`**.

## Backend de guión: `llama-server.exe` (binario oficial) vía HTTP

**Resumen de la decisión final**: el módulo de guión dejó de usar
`transformers`+`bitsandbytes` (el mismo stack que siguen usando imágenes,
audio y música), y también se descartó usar la librería Python
`llama-cpp-python` directamente. La arquitectura final es: el motor lanza
**`llama-server.exe`** (el binario oficial y precompilado de `llama.cpp`,
descargado manualmente, sin compilar nada) como un **proceso aparte**, y le
habla por **HTTP** usando su endpoint compatible con OpenAI
(`/v1/chat/completions`, con streaming). Es el único módulo que cambió de
arquitectura -- los demás no tuvieron el mismo problema de rendimiento
(SDXL-Turbo y ACE-Step corrieron rápido en las mismas pruebas) y siguen con
`transformers`/`diffusers` sin cambios.

### Por qué se descartó `transformers`+`bitsandbytes`

En GPUs Blackwell (RTX 50-series, incluida la RTX 5050) el throughput fue
catastrófico en pruebas reales -- ~0.3-0.4 tokens/segundo con cuantización
4-bit, y todavía solo ~1-2 tokens/segundo con un modelo más chico (3B) SIN
cuantizar en absoluto. Se descartaron, en orden, como causa única:
administración de energía de Windows/NVIDIA, versión del driver, versión de
`bitsandbytes`, `float16` vs `bfloat16`, `attn_implementation` ("eager" vs
"sdpa"), y tamaño del modelo -- la causa de fondo es un problema de madurez
del ecosistema PyTorch para `sm_120` (Blackwell), confirmado con
`torch.cuda.get_device_capability()` devolviendo `(12, 0)` sin error pero
ejecutando en rutas mucho más lentas.

### Por qué se descartó también `llama-cpp-python` (la librería Python)

Compilar `llama-cpp-python` con soporte CUDA en Windows resultó
**consistentemente imposible** en la máquina real de pruebas, sin importar
la combinación probada:
- Visual Studio 2026 → error de versión de compilador no soportada por `nvcc`.
- Visual Studio 2022 (oficialmente soportado por CUDA 12.8) → **mismo
  crash exacto**: `cudafe++` muere con `ACCESS_VIOLATION` (`0xC0000005`),
  incluso en la prueba de identificación de compilador MÁS básica de CMake,
  antes de que cualquier flag del proyecto (`GGML_CUDA_FORCE_CUBLAS`, etc.)
  entrara en juego.
- Wheels precompilados de terceros para Blackwell (`boneylizard/llama-cpp-python-cu128-gemma3`)
  existen, pero solo para Python 3.12 -- este motor usa Python 3.11 (por
  `qwen-tts`), y el wheel para 3.11 de ese mismo repo predata el arreglo
  específico de Blackwell y sí dio error en tiempo de ejecución
  (`CUDA error` en `ggml-cuda.cu`).

Esto confirmó que el problema no es un flag de compilación mal puesto, sino
algo roto en la instalación específica de CUDA Toolkit (vía conda) + `nvcc`
+ Visual Studio en esa máquina -- persiguiéndolo más no era productivo.

### La solución: el binario oficial, sin compilar nada

El propio proyecto `llama.cpp` publica binarios de Windows (y Linux) con
CUDA **ya compilados y mantenidos por el equipo oficial** en
https://github.com/ggml-org/llama.cpp/releases/latest -- construidos en su
propia infraestructura de CI, sin depender de que el Toolkit/compilador de
cada usuario funcione correctamente. Usar ese binario como proceso aparte
(hablándole por HTTP) evita depender de que la compilación funcione en
absoluto en la máquina del usuario.

### Instalación (Windows)

1. Ve a https://github.com/ggml-org/llama.cpp/releases/latest
2. En "Assets", descarga **`llama-<build>-bin-win-cuda-12-x64.zip`**
   (la variante de **CUDA 12**, no CUDA 13, si tu Toolkit es 12.x).
3. Extrae el contenido a una carpeta simple, ej. `C:\llama-cpp-cuda\`.
4. Confirma que ahí aparece `llama-server.exe`.
5. Ajusta `llama_server_exe` en `settings_guion.json` a esa ruta.

No hace falta CMake, Visual Studio, ni `CMAKE_ARGS` para este paso -- es un
ejecutable ya compilado, solo se descarga y extrae.

### Cómo funciona en el motor

`app/modules/guion/service.py`:
1. `load_model()`: descarga el `.gguf` (vía `huggingface_hub.hf_hub_download`,
   respeta `hf_cache_dir`) y lanza `llama-server.exe` como subproceso
   (`subprocess.Popen`), pasándole `-m <ruta al gguf> -ngl <n_gpu_layers>
   -c <n_ctx> --host --port`. Sondea su endpoint `/health` hasta que
   responde (o se agota `llama_server_startup_timeout_seconds`).
2. `_run_generate()`: le hace `POST /v1/chat/completions` con
   `stream: true`, usando `httpx.stream(...)` para leer la respuesta línea
   por línea en formato SSE (`data: {...}\n\n`) y reconstruir el texto
   completo -- con el mismo límite de tiempo de seguridad dinámico de antes
   (cortando la conexión si se excede el presupuesto calculado).
3. `unload_model()`: termina el proceso (`terminate()`, con `kill()` de
   respaldo si no cierra a tiempo) -- libera la VRAM.

### Qué cambió en `settings_guion.json`

```json
{
  "model_repo": "bartowski/Qwen2.5-7B-Instruct-GGUF",
  "model_filename": "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
  "llama_server_exe": "C:/llama-cpp-cuda/llama-server.exe",
  "llama_server_host": "127.0.0.1",
  "llama_server_port": 8090,
  "llama_server_startup_timeout_seconds": 120,
  "n_gpu_layers": 99,
  "n_ctx": 12288,
  "n_batch": 512
}
```

- `model_repo` / `model_filename`: repo de Hugging Face + archivo `.gguf`
  específico (se descarga automáticamente la primera vez). `bartowski` es
  un quantizador de la comunidad ampliamente usado y confiable; el repo
  oficial de Qwen (`Qwen/Qwen2.5-7B-Instruct-GGUF`) parte sus archivos
  Q4_K_M/Q5_K_M en 2 fragmentos que hay que fusionar manualmente -- por eso
  se eligió `bartowski` (archivo único).
- `llama_server_exe`: ruta al `.exe` que descargaste manualmente (paso de
  arriba) -- **ajústala a donde lo hayas extraído tú**, el valor por
  defecto es solo un ejemplo.
- `llama_server_host` / `llama_server_port`: dónde escucha el servidor
  local. `8090` para no chocar con el `8000` del propio motor.
- `n_gpu_layers: 99` -- un número más alto que las capas reales del modelo
  fuerza a `llama.cpp` a poner TODAS las capas en GPU (equivalente a `-1`
  en la librería Python, pero el binario CLI usa un número grande en su
  lugar). Bájalo si te quedas sin VRAM.
- `n_ctx` -- ventana de contexto en tokens (entrada + salida combinadas).
  12288 alcanza cómodo para `max_new_tokens_cap` (8192) más el prompt de
  sistema/usuario.
- `load_in_4bit`, `compute_dtype`, `attn_implementation` **ya no existen**
  -- la cuantización es parte del propio archivo GGUF elegido.
- `repetition_penalty`, `temperature_base`, `top_p`,
  `generation_seconds_per_1k_tokens`, `max_extend_rounds`, etc. -- se
  mantienen igual, mismos conceptos que antes.

### Si usas Docker

`llama_server_exe` en `settings_guion.json` trae una ruta de Windows por
defecto -- si corres en Docker/Linux, cámbiala a la ruta Linux dentro del
contenedor (ver `Dockerfile`, que descarga el binario Linux equivalente;
ajusta la URL del asset ahí, que es ilustrativa).

### Qué NO cambió

- La interfaz pública del módulo (`load_model`, `unload_model`,
  `generate_script`, `generate_plain_text`) es idéntica -- el módulo de
  música (modo `"llm"` de `prompt_generation_mode`) y el orquestador siguen
  funcionando sin cambios.
- Toda la lógica de negocio (extracción de JSON robusta ante relleno,
  validación de escenas incompletas, extensión por rondas, renumerado
  antiduplicados, diagnósticos de inglés/CTA repetido) se mantiene igual --
  solo cambió CÓMO se le pide texto al modelo, no qué se hace con la
  respuesta.

## Historial: intentos previos con `transformers`+`bitsandbytes` (ya no aplican)

Las siguientes secciones (hasta "Bug real: escenas con el mismo
scene_number") documentan el camino de diagnóstico que llevó a la decisión
de arriba -- se mantienen como referencia histórica, pero **ya no reflejan
la configuración actual del motor** (el módulo de guión ya no usa
`bitsandbytes`, `float16`/`bfloat16`, `attn_implementation`, ni
`MaxTimeCriteria` de `transformers`). Las secciones sobre bugs de
extracción/validación de JSON y renumerado de escenas, en cambio, siguen
aplicando igual -- esa lógica no cambió con el nuevo backend.

## Rendimiento catastrófico en GPUs Blackwell (RTX 50-series) con `bitsandbytes`

Si ves algo como `~0.06 tokens/segundo` a `~0.4 tokens/segundo` en el log
(en vez de al menos varios tokens/segundo, incluso en una GPU modesta),
**no es un problema de configuración de este motor** -- es un problema de
compatibilidad de `bitsandbytes` (la librería de cuantización en 4-bit) con
GPUs Blackwell (RTX 5050/5060/5070/5080/5090 y sus variantes laptop),
confirmado en pruebas reales y en un issue abierto del propio repo de
`bitsandbytes` (`bitsandbytes-foundation/bitsandbytes#1937`, *"[Windows]
RTX 5070 Ti (Blackwell sm_120) - quantization support missing"*). Versiones
antiguas de `bitsandbytes` no traen kernels optimizados para esta
arquitectura y la cuantización 4-bit puede caer a una ruta genérica muchísimo
más lenta -- sin ningún error, solo un throughput catastrófico.

**Paso 1 (probablemente resuelve todo): actualizar `bitsandbytes`.** Las
notas de versión más recientes mencionan nuevos kernels 4-bit fusionados que
cubren *"Turing a través de Blackwell"* -- es decir, el soporte puede ya
existir en una versión más nueva de la que tengas instalada:
```powershell
pip install -U bitsandbytes
```
Corre una prueba corta (`duracion_objetivo: "2 min"`) después de
actualizar y revisa la línea de `tokens/segundo` en el log.

**Paso 2 (si el paso 1 no alcanza): evitar `bitsandbytes` por completo,
usando un modelo más chico sin cuantizar.** Un modelo de ~3B en `bfloat16`
(sin 4-bit) cabe cómodo en 8GB de VRAM y no depende de kernels de
cuantización con soporte incierto para tu GPU.

En pruebas reales, ninguno de estos dos pasos resolvió el problema de fondo
(ver la sección "Backend de guión: llama.cpp" más arriba, que es la solución
que sí funcionó) -- se dejan documentados por si en tu caso alguno de los
dos sí alcanza, ya que son mucho más simples que migrar de backend.

## `CUDA error: device-side assert triggered` (proceso queda inutilizable)

Error distinto a los de lentitud/timeout de arriba -- este es un crash real
del kernel de CUDA durante el muestreo de `generate()`
(`torch.multinomial`), típicamente con el mensaje interno *"probability
tensor contains either inf, nan or element < 0"*. Es un problema **conocido
y ampliamente reportado** combinando `float16` con cuantización 4-bit, en
varios modelos (Qwen, Llama, Gemma) y no específico de este motor -- los
logits se desbordan a NaN/Inf en algún punto y la distribución de
probabilidades para el siguiente token queda inválida.

**Una vez que este error ocurre, el contexto de CUDA del proceso queda
inválido para el resto de su vida** -- cualquier llamada CUDA posterior en
el MISMO proceso falla también (confirmado: hasta `torch.cuda.empty_cache()`
al liberar el modelo reventó con el mismo error). No hay forma de
recuperarse sin **reiniciar `uvicorn` por completo** -- reintentar sin
reiniciar no sirve, sigue fallando. `app/core/cuda_errors.py` detecta este
caso específico y devuelve un mensaje claro pidiendo el reinicio, en vez de
un traceback críptico.

**El arreglo real**: `settings_guion.json` ahora usa `compute_dtype:
"bfloat16"` en vez de `float16`. Mismo tamaño en bits, pero mucho más rango
numérico (mismo rango de exponente que fp32) -- evita el desborde que causa
el NaN/Inf en primer lugar. GPUs Ampere en adelante (RTX 30-series o
posterior, incluida la RTX 5050) soportan `bfloat16` nativamente sin
penalización de rendimiento frente a `float16`. Si por algún motivo tu GPU
no soporta bien `bfloat16`, puedes volver a `"float16"` en `compute_dtype`,
pero es más propenso a este error.

## Generación lenta de forma persistente (agota el presupuesto de tiempo en cada intento)

Si tras subir el límite de tiempo dinámico (ver más abajo) los intentos
siguen agotando su presupuesto sin terminar el JSON, el problema no es un
límite mal calibrado -- es que la generación en sí es más lenta de lo que
debería. Dos cambios para atacar esto directamente:

1. **`attn_implementation: "sdpa"`** en `settings_guion.json`: usa la
   atención optimizada nativa de PyTorch (`scaled_dot_product_attention`,
   incluida desde PyTorch 2.0) en vez de la implementación "eager"
   (más lenta, y la que puede quedar activa por defecto en algunas
   combinaciones de versión/arquitectura si no se especifica nada). No
   requiere instalar el paquete `flash-attn` por separado -- notoriamente
   difícil de compilar en Windows. Si por algún motivo no se puede cargar
   así, `load_model()` cae automáticamente a lo que transformers decida por
   defecto, sin romper el arranque.
2. **Medición real de velocidad**: cada llamada a `generate()` ahora loguea
   cuántos tokens generó, en cuánto tiempo, y los tokens/segundo reales --
   en vez de asumir una cifra a ciegas. Si ves algo como
   `~1.50 tokens/segundo`, eso confirma que el cuello de botella es la
   velocidad de generación en tu hardware (Windows + WDDM + 4-bit + GPU de
   gama media suelen dar cifras bajas comparado con Linux), no un bug del
   motor -- y con ese dato puedes ajustar `generation_seconds_per_1k_tokens`
   a un valor realista en vez de adivinar.

**Recomendación práctica**: antes de probar con 10 minutos de video, corre
`/generar-video` con `duracion_objetivo: "2 min"` una vez. Vas a ver en el
log los tokens/segundo reales de tu hardware en un tiempo mucho más corto, y
con ese dato puedes decidir si 10 minutos es razonable esperar (y cuánto
tiempo tomará) antes de lanzar una corrida larga.

## Generación colgada indefinidamente (GPU al 100%, sin logs de error)

Si `generate()` cae en un bucle de repetición (el modelo repite una frase o
token sin nunca emitir el token de fin de secuencia -- un fallo conocido de
la generación por muestreo aleatorio), antes no había nada que lo detuviera
antes de agotar todo `max_new_tokens_cap` (hasta 8192 tokens). En una GPU
modesta eso puede tardar más de una hora, sin ningún error ni log
intermedio -- solo la GPU al 100% sin avanzar (confirmado en pruebas
reales). Dos protecciones en `_run_generate`:

1. **`repetition_penalty`** (1.15 por defecto): penaliza repetir tokens ya
   generados, reduciendo la probabilidad de que el modelo caiga en ese
   bucle en primer lugar.
2. **Límite de tiempo por llamada**, vía `MaxTimeCriteria` de `transformers`.
   Si se agota, la generación se corta ahí -- el texto parcial se procesa
   igual que cualquier intento (si no forma un JSON válido, cuenta como
   intento fallido normal y se reintenta/reporta, en vez de dejar el proceso
   colgado sin límite).

**Importante -- este límite de tiempo se calcula, no es un número fijo.**
Una primera versión usaba un límite fijo (300s) que resultó ser demasiado
agresivo: cortaba generaciones *legítimas* en hardware más lento antes de
que terminaran (confirmado en pruebas reales -- los 3 intentos se cortaban a
mitad del JSON, no por un bucle de repetición; la primera llamada tras
cargar el modelo además tiene overhead extra de "calentamiento" de kernels
CUDA para las capas cuantizadas en 4-bit, empeorando el efecto en el primer
intento). Ahora el presupuesto se calcula así:

```
tiempo_limite = generation_warmup_margin_seconds
              + (max_new_tokens / 1000) * generation_seconds_per_1k_tokens
```

con un techo absoluto en `max_generation_seconds_ceiling` (2400s = 40 min por
defecto) para que nunca vuelva a haber un colgado sin límite. Como
`max_new_tokens` varía por llamada (más grande en la pasada base, más chico
en cada ronda de extensión), el presupuesto de tiempo se ajusta solo -- no
hace falta calcularlo a mano según la duración objetivo del video.

Si en tu hardware las generaciones legítimas siguen cortándose antes de
tiempo, sube `generation_seconds_per_1k_tokens` (por defecto asume 240s por
cada 1000 tokens, ~4 tokens/segundo -- bájalo si tu GPU es más rápida que
eso, o súbelo si es más lenta). Si en cambio ves que un intento tarda
sospechosamente cerca del límite calculado *en cada intento* (y el texto
generado se ve repetitivo/sin sentido en el JSON de debug), es señal de que
sigue cayendo en bucles de repetición -- ahí sí sube `repetition_penalty`
(ej. a 1.3) en vez de darle más tiempo.

## Bug real: escenas con el mismo `scene_number` reutilizaban una imagen

Confirmado con un video real: varias escenas del tramo final (agregadas en
rondas de extensión) terminaron mostrando la misma imagen, sin relación con
el tema del video. Causa raíz: el motor confiaba en que el modelo numerara
bien las escenas nuevas (`scene_number` continuando desde donde iba). Si el
modelo repetía por error un número ya usado, dos escenas distintas quedaban
con el mismo `segment_id` (ej. `scene_20`) -- y al armar el video, la
segunda simplemente sobrescribía a la primera en el mapeo por `segment_id`,
reutilizando su archivo de imagen.

Arreglado con dos capas: `_extend_script` ya no confía en el número que
ponga el modelo para las escenas nuevas de cada ronda (las renumera él
mismo), y `_renumber_scenes_sequentially` vuelve a renumerar TODO el guión
final (1..N en orden de lista) como red de seguridad adicional, sin importar
si el problema viene de la pasada base o de una ronda de extensión.

## CTA repetido dentro de las escenas (no solo al final)

Cuando una ronda de extensión se queda "sin más historia que contar", puede
rellenar con variantes de "suscríbete"/"comenta" en vez de avanzar la trama
-- visible en el video como el CTA repetido varias veces. El prompt de
continuación ahora prohíbe explícitamente ese tipo de contenido en escenas
nuevas (el cierre y CTA reales ya se agregan aparte, una sola vez). Como
diagnóstico adicional, `_check_redundant_cta_in_scenes` revisa el guión
final en busca de palabras típicas de CTA (`suscríb`, `coment`, `síguenos`,
etc.) en escenas que no sean el cta, y deja un `WARNING` en el log si
encuentra alguna -- útil para detectarlo sin tener que ver el video primero.

## Sobre los modelos de IA (investigación solicitada)

Se mantuvieron los mismos modelos que ya habías validado (Qwen2.5-7B-Instruct
4-bit para guión, SDXL-Turbo para imágenes, Qwen3-TTS-1.7B para audio,
ACE-Step v1.5 XL Turbo para música) porque ya estaban dimensionados para 8GB
de VRAM y probados por ti. Investigué alternativas más recientes para tu
mismo perfil de hardware (8GB VRAM):

- **Guión (LLM)**: para 2026, varias comparativas de modelos locales en 8GB
  VRAM ubican a **Qwen3.5-9B** (Q4, ~6-7GB) como referencia de calidad en esa
  franja, y a **Phi-4-mini** (3.8B) como la opción más liviana y confiable
  específicamente para salida JSON estructurada / tool-calling. Si más
  adelante quieres probar alguno, solo cambia `model_id` en
  `settings_guion.json` (ej. `"microsoft/Phi-4-mini-instruct"`) -- no requiere
  tocar código. Ojo: esas comparativas evalúan builds GGUF para
  llama.cpp/Ollama; este motor usa `transformers` + `bitsandbytes` (4-bit), así
  que antes de cambiar el modelo por defecto conviene probar que el repo de
  Hugging Face tenga soporte estándar de `transformers` (no solo GGUF).
- **MoE**: no encontré un modelo MoE que quepa cómodamente en 8GB de VRAM y
  supere claramente a Qwen2.5-7B-Instruct en esta tarea (guiones narrativos +
  JSON estructurado) -- los MoE de calidad competitiva (ej. Mixtral 8x7B)
  necesitan bastante más RAM/VRAM que la de tu equipo. No se hizo el cambio
  por defecto; queda como algo a revisar si en el futuro se amplía el hardware.
- **Imágenes y música**: SDXL-Turbo y ACE-Step Turbo siguen siendo, hasta donde
  pude confirmar, de las opciones más eficientes en su categoría para 8GB de
  VRAM (ambas ya usan pocos pasos de inferencia por diseño) -- no encontré una
  alternativa claramente superior para tu mismo presupuesto de recursos.

## Scripts auxiliares (`scripts/`)

Si `guardar_archivos.<módulo>` está en `true`, el motor ya decodifica y guarda
los archivos automáticamente. Estos scripts son para cuando copias a mano el
JSON de una respuesta de Swagger y quieres decodificarlo tú mismo:

```bash
python scripts/decode_images.py response_images.json
python scripts/decode_audio.py response_audio.json
python scripts/decode_music.py response_music.json
python scripts/save_subtitles.py response_subtitles.json
```

## Próximos pasos sugeridos

- Cuando esta primera versión esté validada end-to-end en tu hardware, agregar
  una UI simple (podría ser un solo HTML/JS que llame a `/generar-video`).
  N8N/LangChain siguen sin ser necesarios para esto -- se evaluarán solo si el
  proyecto crece hacia orquestación multi-canal o multi-video en paralelo.
- Considerar un endpoint de "solo regenerar un paso" (ej. si el guión salió
  bien pero quieres reintentar solo música) reutilizando el `run_id` de una
  corrida anterior -- la base ya está (cada módulo guarda su JSON en
  `output/_debug/<run_id>/`), faltaría un endpoint que lea esos JSON en vez de
  generarlos de nuevo.
