import logging

from fastapi import APIRouter, HTTPException

from app.core.debug_store import new_run_id, save_json, save_media_base64
from app.core.gpu_lock import gpu_lock
from app.core.settings import load_settings
from app.modules.audio.models import AudioRequest, AudioResponse
from app.modules.audio.service import generate_audio

logger = logging.getLogger("motor-contenido.audio")
router = APIRouter(prefix="/audio", tags=["Audio"])


@router.get("/health", summary="Estado del módulo de audio")
async def health():
    settings = load_settings("audio")
    return {"status": "ok", "model": settings["model_id"]}


@router.post(
    "/generar-audio",
    response_model=AudioResponse,
    summary="Genera audio narrado a partir del guión",
    description=(
        "Acepta la salida del módulo de guión (hook/scenes/cta + idioma). La voz "
        "(género, velocidad, tono) se toma de config/settings_audio.json."
    ),
)
async def generar_audio(req: AudioRequest):
    async with gpu_lock:
        try:
            response = generate_audio(req)
        except FileNotFoundError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error inesperado generando audio: {e}")

    run_id = new_run_id()
    save_json("audio", run_id, response.model_dump())
    for seg in response.segments:
        save_media_base64("audio", run_id, f"{seg.segment_id}.wav", seg.audio_base64)
    return response
