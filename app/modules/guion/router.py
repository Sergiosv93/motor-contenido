import logging

from fastapi import APIRouter, HTTPException

from app.core.debug_store import new_run_id, save_json
from app.core.settings import load_settings
from app.modules.guion.models import GuionRequest, GuionResponse
from app.modules.guion.service import LLMGenerationError, generate_script

logger = logging.getLogger("motor-contenido.guion")
router = APIRouter(prefix="/guion", tags=["Guión"])


@router.get("/health", summary="Estado del módulo de guión")
async def health():
    settings = load_settings("guion")
    return {"status": "ok", "model": settings["gemini_model"]}


@router.post(
    "/generar-guion",
    response_model=GuionResponse,
    summary="Genera un guión completo para un video",
    description=(
        "Recibe el JSON general del motor (nicho, audiencia, tema_del_video, tono, "
        "duracion_objetivo, idioma, cta, instrucciones_especiales) y devuelve un guión "
        "estructurado (hook, escenas, cta) listo para los módulos de imágenes, audio y subtítulos. "
        "Usa la API de Gemini (Google, de pago) -- UNA sola llamada al modelo, sin reintentos "
        "automáticos: si la respuesta no es un JSON válido y completo, este endpoint devuelve 502 "
        "de inmediato en vez de gastar cuota adicional intentando corregirlo. No ocupa VRAM local."
    ),
)
async def generar_guion(req: GuionRequest):
    try:
        response = generate_script(req)
    except LLMGenerationError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=502, detail=f"El JSON del modelo no tiene el campo esperado: {e}")
    except RuntimeError as e:
        # Falta GEMINI_API_KEY, o error de conexión/cuota con la API de Gemini
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error inesperado generando el guión: {e}")

    run_id = new_run_id()
    save_json("guion", run_id, response.model_dump())
    return response
