"""
Punto de entrada del motor. El orden de los imports en este archivo importa:
la variable de entorno HF_HOME debe quedar fijada ANTES de que se importe
cualquier router (guion/imagenes/audio/musica importan transformers/diffusers
en cadena, y esas librerías leen HF_HOME la primera vez que se usan). El
'.env' (GEMINI_API_KEY, ver módulo de guión) también debe cargarse ANTES de
que cualquier módulo intente leer esa variable de entorno."""

import logging
import os

from dotenv import load_dotenv

load_dotenv()  # lee .env en la raíz del proyecto -- ANTES de cualquier otra cosa

from app.core.cuda_errors import CUDA_POISON_MESSAGE, is_cuda_context_poisoned  # noqa: E402
from app.core.settings import load_settings, resolve_path  # noqa: E402

_general_settings = load_settings("general")
logging.basicConfig(level=_general_settings.get("log_level", "INFO"))
logger = logging.getLogger("motor-contenido")

# hf_cache_dir (settings_general.json): si se define, todos los modelos de
# Hugging Face (guion, imagenes, audio, musica) se descargan y cachean ahí en
# vez de en el cache por defecto (normalmente C:\Users\<usuario>\.cache\huggingface
# en Windows, o ~/.cache/huggingface en Linux/macOS) -- útil si tu disco C:
# tiene poco espacio y quieres que los pesos vivan en otra unidad.
#
# IMPORTANTE: esto es DISTINTO de poner una ruta local en "model_id". Con
# hf_cache_dir, "model_id" sigue siendo el repo_id de Hugging Face (ej.
# "Qwen/Qwen2.5-7B-Instruct") y el motor se sigue descargando/actualizando
# solo -- lo único que cambia es la carpeta donde se guarda el cache. Una
# ruta local en "model_id" en cambio le dice a transformers/diffusers "cárgalo
# de aquí y NO hay fallback de descarga si no existe" (ver README).
_hf_cache_dir = _general_settings.get("hf_cache_dir")
if _hf_cache_dir:
    _hf_home = str(resolve_path(_hf_cache_dir))
    os.makedirs(_hf_home, exist_ok=True)
    os.environ.setdefault("HF_HOME", _hf_home)
    logger.info(f"HF_HOME fijado en '{_hf_home}' (hf_cache_dir en settings_general.json)")

# Mitiga fragmentación de VRAM en sesiones largas con múltiples llamadas a
# generate() dentro del mismo modelo cargado (ej. las rondas de extensión del
# guión). Debe fijarse ANTES de que se inicialice el contexto de CUDA (por eso
# va aquí, antes de cualquier import que toque torch). Se respeta si el
# usuario ya trae su propio valor fijado a nivel de sistema/terminal.
#
# 'expandable_segments:True' (la opción que PyTorch recomienda en el mensaje
# de error de OOM) SOLO está soportada en Linux -- en Windows genera un
# warning y no hace nada ("expandable_segments not supported on this
# platform"), confirmado en pruebas reales. En Windows se usa en cambio
# 'max_split_size_mb', la opción del allocator "clásico" (sí soportada ahí),
# que limita el tamaño máximo de los bloques que reserva de una vez -- reduce
# huecos sin usar por fragmentación, aunque de forma menos efectiva que
# expandable_segments.
import platform  # noqa: E402

if platform.system() == "Windows":
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "max_split_size_mb:128")
else:
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

# Parche del bug conocido de transformers con 'additional_chat_templates'
# (huggingface/transformers#41813, ver app/core/hf_compat.py) -- se aplica
# UNA vez aquí, de forma centralizada, para proteger a CUALQUIER módulo que
# use transformers internamente (el módulo de audio, vía qwen-tts, lo usa
# aunque el motor no lo llame directo). Antes esto se activaba como efecto
# colateral de que el módulo de guión importara transformers al arrancar --
# desde que guion pasó a usar llama.cpp (ver settings_guion.json) ya no lo
# hace, así que hay que aplicarlo explícitamente acá para no perder la
# protección en el módulo de audio.
from app.core import hf_compat  # noqa: E402

hf_compat.apply()

from fastapi import FastAPI, HTTPException  # noqa: E402

from app.modules.audio.router import router as audio_router  # noqa: E402
from app.modules.edicion.router import router as edicion_router  # noqa: E402
from app.modules.guion.router import router as guion_router  # noqa: E402
from app.modules.imagenes.router import router as imagenes_router  # noqa: E402
from app.modules.musica.router import router as musica_router  # noqa: E402
from app.modules.orchestrator_models import PipelineRequest, PipelineResponse  # noqa: E402
from app.modules.subtitulos.router import router as subtitulos_router  # noqa: E402
from app.orchestrator import run_pipeline  # noqa: E402

app = FastAPI(
    title="Motor de Contenido para Redes Sociales",
    description=(
        "Motor unificado que genera videos completos (guión, imágenes, audio, "
        "subtítulos, música y edición final) para YouTube, Instagram, Facebook "
        "y TikTok, a partir de un único JSON de entrada. Internamente funciona "
        "como si cada funcionalidad fuera un agente independiente -- cada una "
        "expone su propio endpoint bajo /guion, /imagenes, /audio, /subtitulos, "
        "/musica y /edicion, además del endpoint maestro /generar-video que "
        "encadena todo el pipeline automáticamente."
    ),
    version="1.0.0",
)

app.include_router(guion_router)
app.include_router(imagenes_router)
app.include_router(audio_router)
app.include_router(subtitulos_router)
app.include_router(musica_router)
app.include_router(edicion_router)


@app.get("/health", tags=["Monitoreo"], summary="Estado general del motor")
async def health():
    return {"status": "ok", "modules": ["guion", "imagenes", "audio", "subtitulos", "musica", "edicion"]}


@app.post(
    "/generar-video",
    response_model=PipelineResponse,
    tags=["Pipeline completo"],
    summary="Genera un video completo de principio a fin",
    description=(
        "Endpoint maestro: recibe el JSON general del motor (nicho, audiencia, "
        "tema_del_video, tono, duracion_objetivo, idioma, cta, instrucciones_especiales) "
        "y ejecuta automáticamente guión -> imágenes -> audio -> subtítulos -> música -> "
        "edición, fusionando internamente el JSON que necesita cada paso. Los modelos de "
        "IA se cargan y liberan uno a la vez para no exceder la VRAM disponible."
    ),
)
async def generar_video(req: PipelineRequest):
    try:
        return await run_pipeline(req)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error inesperado ejecutando el pipeline completo")
        if is_cuda_context_poisoned(e):
            logger.error(CUDA_POISON_MESSAGE)
            raise HTTPException(status_code=500, detail=CUDA_POISON_MESSAGE)
        raise HTTPException(status_code=500, detail=f"Error inesperado ejecutando el pipeline: {e}")
