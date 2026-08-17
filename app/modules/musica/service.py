import gc
import io
import logging

import numpy as np
import soundfile as sf
import torch

from app.core.settings import load_settings, read_text_file
from app.modules.musica.models import MusicaRequest, MusicaResponse

logger = logging.getLogger("motor-contenido.musica")

INSTRUMENTAL_LYRICS_TAG = "[instrumental]"

_pipeline = None
_loaded_model_id = None


def build_music_prompt(req: MusicaRequest, settings: dict) -> str:
    """El prompt de música NO está fijo en settings_musica.json -- se construye
    a partir del resultado del guión (nicho/tono/tema/audiencia), tal como pide
    el requerimiento. Dos modos, elegidos en settings_musica.json:

    - 'template' (default): rellena prompts/musica_prompt_template.txt con el
      contexto del guión. Determinista, rápido, sin costo de VRAM adicional.
    - 'llm': le pide al modelo de guión (cargándolo brevemente) que redacte un
      prompt musical a medida. Más rico, pero implica una carga/descarga extra
      de VRAM -- úsalo solo si el resultado en modo 'template' no convence.
    """
    mode = settings.get("prompt_generation_mode", "template")

    if mode == "llm":
        from app.modules.guion import service as guion_service

        guion_settings = load_settings("guion")
        system_prompt = read_text_file(settings["llm_system_prompt_path"])
        user_prompt = (
            f"Nicho: {req.guion.nicho}\n"
            f"Tono: {req.guion.tono}\n"
            f"Tema del video: {req.guion.tema_del_video}\n"
            f"Audiencia: {req.guion.audiencia}"
        )
        guion_service.load_model(guion_settings)
        try:
            return guion_service.generate_plain_text(system_prompt, user_prompt)
        finally:
            guion_service.unload_model()

    template = read_text_file(settings["prompt_template_path"])
    return template.format(
        tema_del_video=req.guion.tema_del_video,
        nicho=req.guion.nicho,
        tono=req.guion.tono,
        audiencia=req.guion.audiencia,
    )


def load_model(settings: dict):
    """ACE-Step v1.5 XL Turbo (MIT, sin login). 4B params, guidance-distillado
    y solo 8 pasos de inferencia.

    'use_cpu_offload': por defecto usa enable_model_cpu_offload() como
    margen de seguridad en 8GB de VRAM (el modelo en bf16 ocupa ~8GB solo en
    pesos, muy justo para además caber las activaciones de la difusión). Pero
    en pruebas reales en GPUs Blackwell (RTX 50-series) este offload resultó
    catastróficamente lento (~79s por paso de inferencia, en vez de unos
    pocos segundos) -- probablemente el mismo problema de madurez de
    PyTorch/CUDA en esta arquitectura que ya vimos en el módulo de guión,
    aquí manifestado como transferencias CPU<->GPU muy lentas en vez de
    cómputo lento. Para cuando música se carga, imágenes y guión ya se
    descargaron de VRAM (cada módulo libera antes de que cargue el
    siguiente), así que hay 8GB completos libres -- puede que el modelo
    quepa sin offload. Pon "use_cpu_offload": false en settings_musica.json
    para probarlo: si no hay suficiente VRAM, vas a ver un
    'CUDA out of memory' claro (no un fallo silencioso) -- en ese caso vuelve
    a "true"."""
    global _pipeline, _loaded_model_id

    model_id = settings["model_id"]
    if _pipeline is not None and _loaded_model_id == model_id:
        return

    try:
        from diffusers import AceStepPipeline as _Pipeline
    except ImportError:
        from diffusers import ACEStepPipeline as _Pipeline

    logger.info(f"Cargando modelo de música '{model_id}' en VRAM...")
    _pipeline = _Pipeline.from_pretrained(model_id, dtype=torch.bfloat16)
    _loaded_model_id = model_id

    if hasattr(_pipeline, "vae") and hasattr(_pipeline.vae, "enable_tiling"):
        _pipeline.vae.enable_tiling()

    if torch.cuda.is_available():
        use_cpu_offload = settings.get("use_cpu_offload", True)
        if use_cpu_offload and hasattr(_pipeline, "enable_model_cpu_offload"):
            logger.info("Usando enable_model_cpu_offload() (más seguro en VRAM, pero puede ser lento en Blackwell).")
            _pipeline.enable_model_cpu_offload()
        else:
            logger.info("Cargando el modelo completo en GPU sin offload (use_cpu_offload=false).")
            _pipeline.to("cuda")
        logger.info(f"Modelo cargado. VRAM asignada: {torch.cuda.memory_allocated() / 1e9:.2f} GB")
    else:
        _pipeline.to("cpu")


def unload_model():
    global _pipeline, _loaded_model_id
    if _pipeline is None:
        return

    logger.info("Liberando modelo de música de VRAM...")
    del _pipeline
    _pipeline = None
    _loaded_model_id = None

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.synchronize()
        logger.info(f"VRAM liberada. VRAM asignada ahora: {torch.cuda.memory_allocated() / 1e9:.2f} GB")


def _generate_chunk(prompt, duration, num_inference_steps, guidance_scale, shift, seed) -> np.ndarray:
    generator = None
    if seed is not None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        generator = torch.Generator(device=device).manual_seed(seed)

    kwargs = dict(
        prompt=prompt, audio_duration=duration, num_inference_steps=num_inference_steps,
        guidance_scale=guidance_scale, shift=shift, generator=generator,
    )

    def _call_pipeline(k):
        try:
            return _pipeline(lyrics=INSTRUMENTAL_LYRICS_TAG, **k)
        except TypeError:
            logger.warning("El pipeline no aceptó 'lyrics' -- reintentando sin ese parámetro.")
            return _pipeline(**k)

    try:
        result = _call_pipeline(kwargs)
    except RuntimeError as e:
        # Bug conocido de AceStepPipeline: ciertas duraciones fraccionarias
        # producen un desajuste de tamaño de tensor de +-1 al concatenar
        # 'context_latents' con 'hidden_states' (redondeo interno del
        # pipeline al convertir segundos -> frames de latente). No es un
        # problema de nuestros datos de entrada -- se recupera reintentando
        # con la duración redondeada a segundos enteros, que evita esa
        # conversión fraccionaria.
        if "Sizes of tensors must match" not in str(e):
            raise
        rounded_duration = round(duration)
        logger.warning(
            f"AceStepPipeline falló con duración fraccionaria {duration}s ({e}) -- "
            f"reintentando con duración redondeada a {rounded_duration}s."
        )
        kwargs["audio_duration"] = rounded_duration
        result = _call_pipeline(kwargs)

    return result.audios[0].T.float().cpu().numpy()


def _crossfade_concat(chunks: list[np.ndarray], sample_rate: int, crossfade_seconds: float) -> np.ndarray:
    if len(chunks) == 1:
        return chunks[0]

    crossfade_samples = int(crossfade_seconds * sample_rate)
    result = chunks[0]

    for next_chunk in chunks[1:]:
        cf = min(crossfade_samples, len(result), len(next_chunk))
        if cf <= 0:
            result = np.concatenate([result, next_chunk], axis=0)
            continue

        fade_out = np.linspace(1.0, 0.0, cf).reshape(-1, 1)
        fade_in = np.linspace(0.0, 1.0, cf).reshape(-1, 1)
        head = result[:-cf]
        tail_faded = result[-cf:] * fade_out
        next_faded = next_chunk[:cf] * fade_in
        mixed = tail_faded + next_faded
        rest = next_chunk[cf:]
        result = np.concatenate([head, mixed, rest], axis=0)

    return result


def _generate_background_music(
    prompt, total_duration_seconds, chunk_duration_seconds, crossfade_seconds,
    num_inference_steps, guidance_scale, shift, seed, output_format,
) -> tuple[bytes, float, int, int]:
    if _pipeline is None:
        raise RuntimeError("El modelo de música aún no ha sido cargado.")

    sample_rate = getattr(_pipeline, "sample_rate", 48000)
    remaining = total_duration_seconds
    chunks: list[np.ndarray] = []
    chunk_index = 0
    max_chunk_cap = min(chunk_duration_seconds, 240.0)

    while remaining > 0:
        # crossfade_seconds solo se suma a partir del segundo fragmento en
        # adelante (chunk_index > 0): el primero no tiene un fragmento previo
        # con el que cruzar, así que sumarlo ahí solo introduce una duración
        # fraccionaria innecesaria (ej. 160.5s -> 162.5s), que además parece
        # disparar un bug de redondeo interno de AceStepPipeline con ciertas
        # duraciones no enteras (ver _generate_chunk).
        extra = crossfade_seconds if chunk_index > 0 else 0.0
        this_chunk_duration = min(max_chunk_cap, remaining + extra)
        chunk_seed = None if seed is None else seed + chunk_index

        logger.info(f"Generando fragmento de música {chunk_index + 1} ({this_chunk_duration:.1f}s)...")
        audio = _generate_chunk(prompt, this_chunk_duration, num_inference_steps, guidance_scale, shift, chunk_seed)
        chunks.append(audio)

        remaining -= this_chunk_duration - extra
        chunk_index += 1

    full_audio = _crossfade_concat(chunks, sample_rate, crossfade_seconds)

    target_samples = int(total_duration_seconds * sample_rate)
    if len(full_audio) > target_samples:
        full_audio = full_audio[:target_samples]

    duration_seconds = len(full_audio) / sample_rate
    buffer = io.BytesIO()
    if output_format == "ogg":
        sf.write(buffer, full_audio, sample_rate, format="OGG", subtype="VORBIS")
    else:
        sf.write(buffer, full_audio, sample_rate, format="WAV")
    audio_bytes = buffer.getvalue()

    return audio_bytes, duration_seconds, sample_rate, len(audio_bytes)


def generate_music(req: MusicaRequest) -> MusicaResponse:
    """Genera la música de fondo. Si 'loop_clip_duration_seconds' está
    configurado (no null) en settings_musica.json, se genera SOLO un clip
    corto de esa duración -- no la duración completa del video -- y
    'app/modules/edicion/video_builder.py' lo repite (cicla) con ffmpeg
    hasta cubrir todo el video, truncando la última repetición donde
    corresponda. Esto acelera muchísimo la generación (un clip de 30s en vez
    de, por ejemplo, 10 minutos completos) a costa de que la música se
    repita en vez de variar durante todo el video -- compromiso explícito
    para optimizar tiempo/recursos quando la generación completa resulta
    demasiado lenta."""
    import base64

    settings = load_settings("musica")
    prompt = build_music_prompt(req, settings)

    gap = settings["gap_between_segments_seconds"]
    video_total_duration = sum(s.duration_seconds for s in req.segments) + gap * max(len(req.segments) - 1, 0)

    loop_clip_duration = settings.get("loop_clip_duration_seconds")
    if loop_clip_duration:
        # No tiene sentido generar un clip más largo que el propio video --
        # en ese caso no habría ciclado real, así que se acota al menor de
        # los dos.
        generation_duration = min(loop_clip_duration, video_total_duration)
        logger.info(
            f"'loop_clip_duration_seconds' activo: generando un clip de {generation_duration:.1f}s en vez de "
            f"los {video_total_duration:.1f}s completos del video -- ffmpeg lo va a ciclar (ver "
            f"edicion/video_builder.py) hasta cubrir la duración total, truncando la última repetición."
        )
    else:
        generation_duration = video_total_duration

    params = {
        "prompt": prompt,
        "duration_seconds": generation_duration,
        "video_total_duration_seconds": video_total_duration,
        "loop_clip_duration_seconds": loop_clip_duration,
        "chunk_duration_seconds": settings["chunk_duration_seconds"],
        "crossfade_seconds": settings["crossfade_seconds"],
        "num_inference_steps": settings["num_inference_steps"],
        "guidance_scale": settings["guidance_scale"],
        "shift": settings["shift"],
        "seed": settings.get("seed"),
        "output_format": settings["output_format"],
    }

    try:
        load_model(settings)
        logger.info(f"Generando música | duración a generar={generation_duration:.1f}s (video completo={video_total_duration:.1f}s)")
        audio_bytes, duration, sample_rate, size_bytes = _generate_background_music(
            prompt=prompt, total_duration_seconds=generation_duration,
            chunk_duration_seconds=params["chunk_duration_seconds"], crossfade_seconds=params["crossfade_seconds"],
            num_inference_steps=params["num_inference_steps"], guidance_scale=params["guidance_scale"],
            shift=params["shift"], seed=params["seed"], output_format=params["output_format"],
        )
    finally:
        unload_model()

    return MusicaResponse(
        audio_base64=base64.b64encode(audio_bytes).decode("utf-8"),
        duration_seconds=round(duration, 3), sample_rate=sample_rate, format=params["output_format"],
        size_bytes=size_bytes, prompt_used=prompt, config_used=params,
    )
