import logging

from fastapi import APIRouter, HTTPException

from app.core.debug_store import new_run_id, save_json, save_media_base64
from app.core.gpu_lock import gpu_lock
from app.core.settings import load_settings
from app.modules.musica.models import MusicaRequest, MusicaResponse
from app.modules.musica.service import generate_music

logger = logging.getLogger("motor-contenido.musica")
router = APIRouter(prefix="/musica", tags=["Música"])


@router.get("/health", summary="Estado del módulo de música")
async def health():
    settings = load_settings("musica")
    return {"status": "ok", "model": settings["model_id"]}


@router.post(
    "/generar-musica",
    response_model=MusicaResponse,
    summary="Genera una pista continua de música de fondo para todo el video",
    description=(
        "Recibe 'segments' del módulo de audio (para la duración) y 'guion' "
        "(nicho/tono/tema/audiencia) para construir el prompt musical de forma "
        "dinámica a partir del guión, en vez de usar un prompt fijo."
    ),
)
async def generar_musica(req: MusicaRequest):
    async with gpu_lock:
        try:
            response = generate_music(req)
        except (FileNotFoundError, ValueError) as e:
            raise HTTPException(status_code=500, detail=f"Error de configuración: {e}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error inesperado generando música: {e}")

    run_id = new_run_id()
    save_json("musica", run_id, response.model_dump())
    save_media_base64("musica", run_id, f"musica.{response.format}", response.audio_base64)
    return response
