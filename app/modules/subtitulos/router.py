import logging

from fastapi import APIRouter, HTTPException

from app.core.debug_store import new_run_id, save_json, save_media_text
from app.core.settings import load_settings
from app.modules.subtitulos.models import SubtitulosRequest, SubtitulosResponse
from app.modules.subtitulos.service import generate_subtitles

logger = logging.getLogger("motor-contenido.subtitulos")
router = APIRouter(prefix="/subtitulos", tags=["Subtítulos"])


@router.get("/health", summary="Estado del módulo de subtítulos")
async def health():
    return {"status": "ok", "model": "ninguno (determinista, sin IA)"}


@router.post(
    "/generar-subtitulos",
    response_model=SubtitulosResponse,
    summary="Genera subtítulos .srt/.vtt a partir del guión + audio combinados",
)
async def generar_subtitulos(req: SubtitulosRequest):
    try:
        response = generate_subtitles(req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error inesperado generando subtítulos: {e}")

    run_id = new_run_id()
    save_json("subtitulos", run_id, response.model_dump())
    save_media_text("subtitulos", run_id, f"subtitulos.{response.output_format}", response.subtitle_content)
    return response
