from pydantic import BaseModel, Field


class SceneInput(BaseModel):
    scene_number: int
    visual_description: str


class HookCtaInput(BaseModel):
    visual_description: str


class ImagenesRequest(BaseModel):
    """Acepta directamente la salida del módulo de guión (hook/scenes/cta) --
    usa 'visual_description' de cada uno. Todos los parámetros de generación
    (aspect ratio, pasos, formato, calidad) viven en
    config/settings_imagenes.json, no en este request.

    'style_images_prompt': el ESTILO visual (ej. "analog photography, 35mm
    film, cinematic lighting...") ya NO es fijo -- viene del propio guión
    (GuionResponse.style_prompt), generado por el LLM según el nicho/tono de
    CADA video, para que un canal de terror y uno de finanzas no usen el
    mismo estilo de imagen. Si no se manda (None), se usa
    settings_imagenes.json["style_prompt"] como respaldo."""

    hook: HookCtaInput
    scenes: list[SceneInput]
    cta: HookCtaInput
    style_images_prompt: str | None = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "hook": {"visual_description": "A dark, isolated Mexican village at night under moonlight"},
                "scenes": [
                    {"scene_number": 1, "visual_description": "An abandoned house at the end of a dark street"},
                    {"scene_number": 2, "visual_description": "A glowing red eye looking through a broken window"},
                ],
                "cta": {"visual_description": "A slow fade to black, subtle and ominous"},
                "style_images_prompt": "analog photography, 35mm film, cinematic lighting, hyperrealistic, grainy, vignette",
            }
        }
    }


class ImageResult(BaseModel):
    segment_id: str = Field(..., description="'hook', 'scene_<n>' o 'cta'")
    scene_number: int | None = None
    image_base64: str
    width: int
    height: int
    format: str
    size_bytes: int


class ImagenesResponse(BaseModel):
    images: list[ImageResult]
    scene_count: int
    model_used: str
    config_used: dict
