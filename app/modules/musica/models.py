from pydantic import BaseModel, Field


class AudioSegmentInfo(BaseModel):
    segment_id: str
    scene_number: int | None = None
    duration_seconds: float


class GuionContexto(BaseModel):
    """Contexto del guión usado ÚNICAMENTE para construir el prompt musical --
    así el prompt 'debe ser generado por el resultado del guión', como pide
    el requerimiento, y no queda un texto fijo en settings_musica.json."""

    nicho: str
    tono: str
    tema_del_video: str
    audiencia: str


class MusicaRequest(BaseModel):
    segments: list[AudioSegmentInfo] = Field(..., description="segments del módulo de audio, para la duración total")
    guion: GuionContexto = Field(..., description="Contexto del guión para generar el prompt musical dinámicamente")

    model_config = {
        "json_schema_extra": {
            "example": {
                "segments": [
                    {"segment_id": "hook", "duration_seconds": 5.28},
                    {"segment_id": "scene_1", "scene_number": 1, "duration_seconds": 3.2},
                    {"segment_id": "cta", "duration_seconds": 3.28},
                ],
                "guion": {
                    "nicho": "historias de misterio y terror narrado",
                    "tono": "narrativo, envolvente, con suspenso creciente",
                    "tema_del_video": "una leyenda urbana sobre una casa abandonada",
                    "audiencia": "adultos jóvenes de 18-35 años fans del true crime",
                },
            }
        }
    }


class MusicaResponse(BaseModel):
    audio_base64: str
    duration_seconds: float
    sample_rate: int
    format: str
    size_bytes: int
    prompt_used: str
    config_used: dict
