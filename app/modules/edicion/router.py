import logging

from fastapi import APIRouter, HTTPException

from app.core.debug_store import new_run_id, save_json
from app.modules.edicion.models import EdicionRequest, EdicionResponse
from app.modules.edicion.service import edit_video

logger = logging.getLogger("motor-contenido.edicion")
router = APIRouter(prefix="/edicion", tags=["Edición"])


@router.get("/health", summary="Estado del módulo de edición")
async def health():
    return {"status": "ok", "model": "ninguno (ffmpeg puro)"}


@router.post(
    "/editar-video",
    response_model=EdicionResponse,
    summary="Integra audio + imágenes + subtítulos + música en el video final",
)
async def editar_video(req: EdicionRequest):
    run_id = new_run_id()
    try:
        response = edit_video(req, run_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error inesperado editando el video: {e}")

    save_json("edicion", run_id, response.model_dump())
    return response
