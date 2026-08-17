from typing import Literal, Optional

from pydantic import BaseModel, Field


class AudioSegmentInput(BaseModel):
    segment_id: str
    scene_number: Optional[int] = None
    duration_seconds: float
    sample_rate: int
    audio_base64: str


class AudioInput(BaseModel):
    segments: list[AudioSegmentInput]


class ImageInput(BaseModel):
    segment_id: str
    scene_number: Optional[int] = None
    image_base64: str
    width: int
    height: int
    format: str


class ImagesInput(BaseModel):
    images: list[ImageInput]


class SubtitlesInput(BaseModel):
    subtitle_content: str
    output_format: Literal["srt", "vtt"] = "srt"


class MusicInput(BaseModel):
    audio_base64: str
    duration_seconds: float
    sample_rate: int
    format: str


class EdicionRequest(BaseModel):
    """A diferencia de los demás módulos, aquí cada fuente va envuelta en su
    propia clave ('audio', 'images', 'subtitles', 'music') para evitar choques
    de nombres (ej. 'segments' aparece tanto en audio como en música).

    subtitles y music siguen siendo bloques de DATOS opcionales (puedes editar
    un video sin música o sin subtítulos quemados) -- eso no es un "parámetro
    de generación", es contenido opcional. Todos los parámetros de generación
    (zoom, transición, fps, volumen, estilo de subtítulo) viven en
    config/settings_edicion.json."""

    audio: AudioInput
    images: ImagesInput
    subtitles: Optional[SubtitlesInput] = None
    music: Optional[MusicInput] = None
    output_filename: Optional[str] = Field(default=None, description="Nombre del archivo final, sin ruta")

    model_config = {"extra": "ignore"}


class EdicionResponse(BaseModel):
    video_path: str
    duration_seconds: float
    width: int
    height: int
    fps: int
    size_bytes: int
    config_used: dict
