from pydantic import BaseModel, Field


class SceneInput(BaseModel):
    scene_number: int
    narration: str


class HookCtaInput(BaseModel):
    text: str


class AudioRequest(BaseModel):
    """Acepta directamente la salida del módulo de guión (hook/scenes/cta) --
    usa 'text'/'narration' de cada uno. La voz (género, velocidad, tono,
    idioma) y si se narra el CTA vienen de config/settings_audio.json y del
    'idioma' que trae el guión -- no son parámetros del request."""

    hook: HookCtaInput
    scenes: list[SceneInput]
    cta: HookCtaInput
    idioma: str = Field(..., description="Idioma de la narración, tal como lo devolvió el módulo de guión")

    model_config = {
        "json_schema_extra": {
            "example": {
                "hook": {"text": "En las profundidades del Bajío mexicano, hay un lugar donde la realidad se vuelve incierta..."},
                "scenes": [
                    {"scene_number": 1, "narration": "Bajamos la carretera asfaltada hacia las afueras..."},
                    {"scene_number": 2, "narration": "El nombre de este pueblo es Llano de las Luces..."},
                ],
                "cta": {"text": "Suscríbete para no perderte la continuación de esta historia."},
                "idioma": "es",
            }
        }
    }


class AudioSegmentResult(BaseModel):
    segment_id: str = Field(..., description="'hook', 'scene_<n>' o 'cta'")
    scene_number: int | None = None
    audio_base64: str
    duration_seconds: float
    sample_rate: int


class AudioResponse(BaseModel):
    segments: list[AudioSegmentResult]
    scene_count: int
    voice_used: dict
