from pydantic import BaseModel, Field


class SceneNarrationInput(BaseModel):
    scene_number: int
    narration: str


class HookCtaInput(BaseModel):
    text: str


class AudioSegmentInfo(BaseModel):
    segment_id: str
    scene_number: int | None = None
    duration_seconds: float


class SubtitulosRequest(BaseModel):
    """Combina el guión (hook/scenes/cta -- para el TEXTO) con el audio
    (segments -- para la DURACIÓN real). El motor arma esto automáticamente
    en el pipeline completo; si se usa este endpoint suelto desde Swagger,
    hay que pasar ambos JSON combinados manualmente."""

    hook: HookCtaInput
    scenes: list[SceneNarrationInput]
    cta: HookCtaInput
    segments: list[AudioSegmentInfo]

    model_config = {"extra": "ignore"}


class SegmentSubtitleResult(BaseModel):
    segment_id: str
    scene_number: int | None = None
    cue_count: int
    start_offset_seconds: float
    end_offset_seconds: float


class SubtitulosResponse(BaseModel):
    subtitle_content: str = Field(..., description="Contenido completo del .srt/.vtt")
    output_format: str
    segments: list[SegmentSubtitleResult]
    total_duration_seconds: float
    config_used: dict
