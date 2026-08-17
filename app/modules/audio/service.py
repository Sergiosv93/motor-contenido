import gc
import io
import logging

import librosa
import numpy as np
import soundfile as sf
import torch

from app.core.settings import load_settings, resolve_path
from app.modules.audio.models import AudioRequest, AudioResponse, AudioSegmentResult

logger = logging.getLogger("motor-contenido.audio")

_LANGUAGE_MAP = {
    "es": "Spanish", "español": "Spanish", "en": "English", "english": "English",
    "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "de": "German",
    "fr": "French", "ru": "Russian", "pt": "Portuguese", "it": "Italian", "auto": "Auto",
}

_model = None
_loaded_model_id = None


def _map_language(code: str) -> str:
    return _LANGUAGE_MAP.get(code.strip().lower(), code)


def _reference(gender: str, settings: dict) -> tuple[str, str]:
    """Devuelve (ruta_audio, texto_transcrito) del audio de referencia de ese género.
    La transcripción se lee de un .txt con el mismo nombre que el .wav (evita
    problemas de saltos de línea/comillas que había con .env)."""
    filename = settings["voice_female_file"] if gender == "female" else settings["voice_male_file"]
    voices_dir = resolve_path(settings["voice_samples_path"])
    audio_path = voices_dir / filename
    text_path = audio_path.with_suffix(".txt")

    if not audio_path.is_file():
        raise FileNotFoundError(
            f"No se encontró el audio de referencia de voz '{gender}' en: {audio_path}. "
            f"Coloca un WAV de 10-20s de habla limpia y de dominio público ahí (ver README)."
        )
    if not text_path.is_file():
        raise FileNotFoundError(
            f"Falta el archivo de transcripción '{text_path}'. Debe contener EXACTAMENTE "
            f"lo que se escucha en '{filename}'."
        )

    text = text_path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"El archivo de transcripción '{text_path}' está vacío.")

    return str(audio_path), text


def load_model(settings: dict):
    global _model, _loaded_model_id

    model_id = settings["model_id"]
    if _model is not None and _loaded_model_id == model_id:
        return

    from qwen_tts import Qwen3TTSModel  # import perezoso

    logger.info(f"Cargando modelo de audio '{model_id}' en VRAM...")
    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    _model = Qwen3TTSModel.from_pretrained(model_id, device_map=device, dtype=torch.bfloat16)
    _loaded_model_id = model_id

    if torch.cuda.is_available():
        logger.info(f"Modelo cargado. VRAM asignada: {torch.cuda.memory_allocated() / 1e9:.2f} GB")


def unload_model():
    global _model, _loaded_model_id
    if _model is None:
        return

    logger.info("Liberando modelo de audio de VRAM...")
    del _model
    _model = None
    _loaded_model_id = None

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.synchronize()
        logger.info(f"VRAM liberada. VRAM asignada ahora: {torch.cuda.memory_allocated() / 1e9:.2f} GB")


def _generate_one(text: str, gender: str, speed: float, pitch_semitones: float, language: str, settings: dict):
    if _model is None:
        raise RuntimeError("El modelo de audio aún no ha sido cargado.")

    ref_audio_path, ref_text = _reference(gender, settings)
    mapped_language = _map_language(language)

    voice_clone_prompt = _model.create_voice_clone_prompt(
        ref_audio=ref_audio_path, ref_text=ref_text, x_vector_only_mode=False
    )
    wavs, sample_rate = _model.generate_voice_clone(
        text=text, language=mapped_language, voice_clone_prompt=voice_clone_prompt
    )

    audio = np.array(wavs[0], dtype=np.float32)
    if speed != 1.0:
        audio = librosa.effects.time_stretch(audio, rate=speed)
    if pitch_semitones != 0.0:
        audio = librosa.effects.pitch_shift(audio, sr=sample_rate, n_steps=pitch_semitones)

    duration_seconds = len(audio) / sample_rate
    buffer = io.BytesIO()
    sf.write(buffer, audio, sample_rate, format="WAV")
    buffer.seek(0)
    return buffer.read(), duration_seconds, sample_rate


def _build_segments(req: AudioRequest, include_cta: bool) -> list[tuple[str, int | None, str]]:
    segments: list[tuple[str, int | None, str]] = [("hook", None, req.hook.text)]
    for scene in req.scenes:
        segments.append((f"scene_{scene.scene_number}", scene.scene_number, scene.narration))
    if include_cta:
        segments.append(("cta", None, req.cta.text))
    return segments


def generate_audio(req: AudioRequest) -> AudioResponse:
    import base64

    settings = load_settings("audio")
    voice = settings["voice"]
    include_cta = settings.get("include_cta", True)
    segments_spec = _build_segments(req, include_cta)
    results: list[AudioSegmentResult] = []

    try:
        load_model(settings)
        for segment_id, scene_number, text in segments_spec:
            logger.info(f"Generando audio | segment_id='{segment_id}' ({len(text)} caracteres)")
            audio_bytes, duration, sample_rate = _generate_one(
                text=text, gender=voice["gender"], speed=voice["speed"],
                pitch_semitones=voice["pitch_semitones"], language=req.idioma, settings=settings,
            )
            results.append(
                AudioSegmentResult(
                    segment_id=segment_id, scene_number=scene_number,
                    audio_base64=base64.b64encode(audio_bytes).decode("utf-8"),
                    duration_seconds=round(duration, 2), sample_rate=sample_rate,
                )
            )
    finally:
        unload_model()

    return AudioResponse(segments=results, scene_count=len(req.scenes), voice_used=voice)
