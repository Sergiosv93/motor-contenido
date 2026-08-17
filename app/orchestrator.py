"""
Orquestador del pipeline completo.

Recibe el JSON general del motor (nicho, audiencia, tema_del_video, tono,
duracion_objetivo, idioma, cta, instrucciones_especiales) y ejecuta, en orden,
los 6 módulos -- guión -> imágenes -> audio -> subtítulos -> música -> edición
-- fusionando internamente el JSON que cada paso necesita del anterior, tal
como pedía el requerimiento ("si un siguiente paso requiere unión de JSON,
encárgate de unirlos antes").

Todo corre secuencialmente bajo un único run_id compartido, así que:
- Los archivos de debug/salida de los 6 pasos quedan en la misma carpeta
  (output/<run_id>/...), fáciles de inspeccionar juntos.
- Los modelos de IA (guión, imágenes, audio, música) se cargan y liberan uno
  a la vez, nunca en paralelo -- indispensable con 8GB de VRAM compartidos.
"""

import logging
import re

from app.core.debug_store import new_run_id, output_dir_for_run, save_json, save_media_base64, save_media_text
from app.core.gpu_lock import gpu_lock
from app.core.settings import load_settings
from app.modules.audio.models import AudioRequest, HookCtaInput as AudioHookCtaInput, SceneInput as AudioSceneInput
from app.modules.audio.service import generate_audio
from app.modules.edicion.models import (
    AudioInput as EdicionAudioInput,
    EdicionRequest,
    ImagesInput as EdicionImagesInput,
    MusicInput as EdicionMusicInput,
    SubtitlesInput as EdicionSubtitlesInput,
)
from app.modules.edicion.service import edit_video
from app.modules.guion.models import GuionRequest, GuionResponse
from app.modules.guion.service import generate_script
from app.modules.imagenes.models import HookCtaInput as ImgHookCtaInput, ImagenesRequest, SceneInput as ImgSceneInput
from app.modules.imagenes.service import generate_images
from app.modules.musica.models import AudioSegmentInfo as MusicaAudioSegmentInfo, GuionContexto, MusicaRequest
from app.modules.musica.service import generate_music
from app.modules.orchestrator_models import PipelineRequest, PipelineResponse
from app.modules.subtitulos.models import (
    AudioSegmentInfo as SubAudioSegmentInfo,
    HookCtaInput as SubHookCtaInput,
    SceneNarrationInput as SubSceneInput,
    SubtitulosRequest,
)
from app.modules.subtitulos.service import generate_subtitles

logger = logging.getLogger("motor-contenido.orchestrator")


def _guion_to_imagenes_request(guion: GuionResponse) -> ImagenesRequest:
    return ImagenesRequest(
        hook=ImgHookCtaInput(visual_description=guion.hook.visual_description),
        scenes=[ImgSceneInput(scene_number=s.scene_number, visual_description=s.visual_description) for s in guion.scenes],
        cta=ImgHookCtaInput(visual_description=guion.cta.visual_description),
        style_images_prompt=guion.style_prompt,
    )


def _guion_to_audio_request(guion: GuionResponse) -> AudioRequest:
    return AudioRequest(
        hook=AudioHookCtaInput(text=guion.hook.text),
        scenes=[AudioSceneInput(scene_number=s.scene_number, narration=s.narration) for s in guion.scenes],
        cta=AudioHookCtaInput(text=guion.cta.text),
        idioma=guion.idioma,
    )


def _guion_audio_to_subtitulos_request(guion: GuionResponse, audio_segments: list) -> SubtitulosRequest:
    return SubtitulosRequest(
        hook=SubHookCtaInput(text=guion.hook.text),
        scenes=[SubSceneInput(scene_number=s.scene_number, narration=s.narration) for s in guion.scenes],
        cta=SubHookCtaInput(text=guion.cta.text),
        segments=[
            SubAudioSegmentInfo(segment_id=s.segment_id, scene_number=s.scene_number, duration_seconds=s.duration_seconds)
            for s in audio_segments
        ],
    )


async def run_pipeline(req: PipelineRequest) -> PipelineResponse:
    run_id = new_run_id()
    general = load_settings("general")
    logger.info(f"Iniciando pipeline completo | run_id={run_id} | tema='{req.tema_del_video}'")

    guion_req = GuionRequest(
        nicho=req.nicho,
        audiencia=req.audiencia,
        tema_del_video=req.tema_del_video,
        tono=req.tono,
        duracion_objetivo=req.duracion_objetivo,
        idioma=req.idioma,
        cta=req.cta,
        instrucciones_especiales=req.instrucciones_especiales,
    )

    # --- 1) Guión (Gemini vía API -- no usa GPU local, no necesita gpu_lock) ---
    guion = generate_script(guion_req)
    save_json("guion", run_id, guion.model_dump())

    # --- 2) Imágenes (a partir del guión) ---
    imagenes_req = _guion_to_imagenes_request(guion)
    async with gpu_lock:
        imagenes = generate_images(imagenes_req)
    save_json("imagenes", run_id, imagenes.model_dump())
    for img in imagenes.images:
        save_media_base64("imagenes", run_id, f"{img.segment_id}.{img.format}", img.image_base64)

    # --- 3) Audio (a partir del guión) ---
    audio_req = _guion_to_audio_request(guion)
    async with gpu_lock:
        audio = generate_audio(audio_req)
    save_json("audio", run_id, audio.model_dump())
    for seg in audio.segments:
        save_media_base64("audio", run_id, f"{seg.segment_id}.wav", seg.audio_base64)

    # --- 4) Subtítulos (guión + duraciones reales de audio) ---
    subtitulos_req = _guion_audio_to_subtitulos_request(guion, audio.segments)
    subtitulos = generate_subtitles(subtitulos_req)
    save_json("subtitulos", run_id, subtitulos.model_dump())
    save_media_text("subtitulos", run_id, f"subtitulos.{subtitulos.output_format}", subtitulos.subtitle_content)

    # --- 5) Música (duraciones de audio + contexto del guión, para el prompt dinámico) ---
    musica_req = MusicaRequest(
        segments=[
            MusicaAudioSegmentInfo(segment_id=s.segment_id, scene_number=s.scene_number, duration_seconds=s.duration_seconds)
            for s in audio.segments
        ],
        guion=GuionContexto(nicho=req.nicho, tono=req.tono, tema_del_video=req.tema_del_video, audiencia=req.audiencia),
    )
    async with gpu_lock:
        musica = generate_music(musica_req)
    save_json("musica", run_id, musica.model_dump())
    save_media_base64("musica", run_id, f"musica.{musica.format}", musica.audio_base64)

    # --- 6) Edición final (audio + imágenes + subtítulos + música) ---
    edicion_req = EdicionRequest(
        audio=EdicionAudioInput(
            segments=[
                {
                    "segment_id": s.segment_id,
                    "scene_number": s.scene_number,
                    "duration_seconds": s.duration_seconds,
                    "sample_rate": s.sample_rate,
                    "audio_base64": s.audio_base64,
                }
                for s in audio.segments
            ]
        ),
        images=EdicionImagesInput(
            images=[
                {
                    "segment_id": i.segment_id,
                    "scene_number": i.scene_number,
                    "image_base64": i.image_base64,
                    "width": i.width,
                    "height": i.height,
                    "format": i.format,
                }
                for i in imagenes.images
            ]
        ),
        subtitles=EdicionSubtitlesInput(subtitle_content=subtitulos.subtitle_content, output_format=subtitulos.output_format),
        music=EdicionMusicInput(
            audio_base64=musica.audio_base64, duration_seconds=musica.duration_seconds,
            sample_rate=musica.sample_rate, format=musica.format,
        ),
        output_filename=re.sub(r"[^a-zA-Z0-9_-]+", "_", req.tema_del_video.strip())[:60].strip("_") or "video",
    )
    edicion = edit_video(edicion_req, run_id)
    save_json("edicion", run_id, edicion.model_dump())

    logger.info(f"Pipeline completo | run_id={run_id} | video final: {edicion.video_path}")

    return PipelineResponse(
        run_id=run_id,
        output_dir=str(output_dir_for_run(run_id)) if general.get("debug_mode") else "",
        guion=guion,
        video_path=edicion.video_path,
        duration_seconds=edicion.duration_seconds,
        width=edicion.width,
        height=edicion.height,
    )
