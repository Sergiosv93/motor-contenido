from pydantic import BaseModel, Field, field_validator
import re

from app.modules.guion.models import GuionResponse


class PipelineRequest(BaseModel):
    """JSON de entrada ÚNICO del motor de contenido para redes sociales.
    Todos los campos son obligatorios (ver requerimiento)."""

    nicho: str = Field(..., min_length=1, description="Tema central del canal (ej. finanzas personales, historia, misterios, salud, tecnología, superación personal)")
    audiencia: str = Field(..., min_length=1, description="Espectador ideal: edad, intereses, nivel de conocimiento, problema, objetivo")
    tema_del_video: str = Field(..., min_length=1, description="Título o tema específico del video a producir")
    tono: str = Field(..., min_length=1, description="Estilo narrativo del canal (ej. educativo serio, inspiracional, dramático, conversacional, misterioso)")
    duracion_objetivo: str = Field(..., description="Duración aproximada del video en minutos (ej. '8 min', '12 min', '20 min')")
    idioma: str = Field(..., min_length=1, description="Idioma en el que debe estar escrito el guión")
    cta: str = Field(..., min_length=1, description="Acción que se quiere que tome el espectador al final")
    instrucciones_especiales: str = Field(
        ..., description="Estilo particular, palabras a evitar, referencias sí/no, personajes, formatos específicos. "
        "Si no aplica, envía una cadena explícita como 'ninguna'."
    )

    @field_validator("duracion_objetivo")
    @classmethod
    def _debe_contener_un_numero(cls, v: str) -> str:
        if not re.search(r"\d+", v):
            raise ValueError("duracion_objetivo debe incluir un número de minutos, ej. '10 min'")
        return v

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


class PipelineResponse(BaseModel):
    run_id: str = Field(..., description="Identificador único de esta corrida; agrupa todos los archivos de debug/salida")
    output_dir: str = Field(..., description="Carpeta con los JSON/archivos intermedios, vacío si debug_mode=false")
    guion: GuionResponse = Field(..., description="Guión generado, incluido para trazabilidad (títulos, hook, escenas, cta)")
    video_path: str
    duration_seconds: float
    width: int
    height: int
