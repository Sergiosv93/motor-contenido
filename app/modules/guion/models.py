import re

from pydantic import BaseModel, Field, field_validator


class GuionRequest(BaseModel):
    """JSON de entrada general del motor (ver README) -- todos los campos son
    obligatorios, tal como lo pide el requerimiento: ya no se aceptan parámetros
    opcionales de generación en el body, esos ahora viven en settings_guion.json."""

    nicho: str = Field(..., min_length=1, description="Tema central del canal (ej. finanzas personales, historia, misterios)")
    audiencia: str = Field(..., min_length=1, description="Espectador ideal: edad, intereses, nivel, problema, objetivo")
    tema_del_video: str = Field(..., min_length=1, description="Título o tema específico del video")
    tono: str = Field(..., min_length=1, description="Estilo narrativo (ej. educativo serio, inspiracional, misterioso)")
    duracion_objetivo: str = Field(..., description="Duración aproximada, ej. '8 min', '12 min', '20'")
    idioma: str = Field(..., min_length=1, description="Idioma del guión, ej. 'es', 'español', 'en'")
    cta: str = Field(..., min_length=1, description="Acción deseada al final: suscribirse, comentar, visitar link, etc.")
    instrucciones_especiales: str = Field(
        ..., description="Estilo particular, palabras a evitar, referencias sí/no, formatos específicos. "
        "Si no aplica, envía una cadena explícita como 'ninguna'."
    )

    @field_validator("duracion_objetivo")
    @classmethod
    def _debe_contener_un_numero(cls, v: str) -> str:
        if not re.search(r"\d+", v):
            raise ValueError("duracion_objetivo debe incluir un número de minutos, ej. '10 min'")
        return v

    def duracion_minutos(self) -> int:
        match = re.search(r"\d+", self.duracion_objetivo)
        minutos = int(match.group())
        # Techo de seguridad generoso (no un límite de "esto es lo máximo
        # razonable") -- solo evita un valor absurdo (ej. un typo de "1000
        # min") disparando un guion imposiblemente largo. 60 min cubre
        # cómodo el caso de uso real de este motor (videos largos de
        # YouTube, hasta 20-30 min, con margen).
        return max(1, min(minutos, 60))

    model_config = {
        "json_schema_extra": {
            "example": {
                "nicho": "historias de misterio y terror narrado",
                "audiencia": "adultos jóvenes de 18-35 años que disfrutan del true crime y las leyendas urbanas",
                "tema_del_video": "una leyenda urbana sobre una casa abandonada en un pueblo mexicano",
                "tono": "narrativo, envolvente, con suspenso creciente",
                "duracion_objetivo": "10 min",
                "idioma": "es",
                "cta": "suscribirse al canal y comentar si conocen una leyenda similar",
                "instrucciones_especiales": "evitar groserías, no mencionar marcas registradas",
            }
        }
    }


class Scene(BaseModel):
    scene_number: int
    narration: str
    visual_description: str
    estimated_duration_seconds: int


class HookCta(BaseModel):
    text: str
    visual_description: str


class GuionResponse(BaseModel):
    title_options: list[str]
    hook: HookCta
    scenes: list[Scene]
    cta: HookCta
    style_prompt: str
    word_count: int
    estimated_duration_minutes: float
    idioma: str
    raw_model: str
