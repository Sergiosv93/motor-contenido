import logging

from fastapi import APIRouter, HTTPException

from app.core.debug_store import new_run_id, save_json, save_media_base64
from app.core.gpu_lock import gpu_lock
from app.core.settings import load_settings
from app.modules.imagenes.models import ImagenesRequest, ImagenesResponse
from app.modules.imagenes.service import generate_images

logger = logging.getLogger("motor-contenido.imagenes")
router = APIRouter(prefix="/imagenes", tags=["Imágenes"])


@router.get("/health", summary="Estado del módulo de imágenes")
async def health():
    settings = load_settings("imagenes")
    return {"status": "ok", "model": settings["model_id"]}


@router.post(
    "/generar-imagenes",
    response_model=ImagenesResponse,
    summary="Genera una imagen por hook, escena y cta a partir del guión",
    description=(
        "Acepta directamente la salida del módulo de guión (hook/scenes/cta). "
        "Los parámetros de imagen (estilo, aspect ratio, pasos, formato) se toman "
        "de config/settings_imagenes.json."
    ),
)
async def generar_imagenes(req: ImagenesRequest):
    async with gpu_lock:
        try:
            response = generate_images(req)
        except (FileNotFoundError, ValueError) as e:
            raise HTTPException(status_code=500, detail=f"Error de configuración: {e}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error inesperado generando imágenes: {e}")

    run_id = new_run_id()
    save_json("imagenes", run_id, response.model_dump())
    for img in response.images:
        save_media_base64("imagenes", run_id, f"{img.segment_id}.{img.format}", img.image_base64)
    return response
