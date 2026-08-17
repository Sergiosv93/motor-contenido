#!/usr/bin/env python3
"""
Genera el audio (TTS) de forma independiente, desde línea de comandos.

Uso:
    python cli/audio.py guion.json [-o output_dir]

'guion.json' es la salida de cli/guion.py -- usa 'hook', 'scenes', 'cta' e
'idioma' de ahí.

Escribe 'audio.json' + un .wav por segmento (hook.wav, scene_1.wav, ...,
cta.wav -- este último solo si 'include_cta: true' en settings_audio.json)
en el directorio de salida.
"""

import argparse
from pathlib import Path

from _common import add_project_root_to_syspath, load_json, write_base64_file, write_json

add_project_root_to_syspath()

from app.modules.audio.models import AudioRequest, HookCtaInput, SceneInput  # noqa: E402
from app.modules.audio.service import generate_audio  # noqa: E402


def _guion_dict_to_audio_request(guion: dict) -> AudioRequest:
    """Mismo mapeo que app/orchestrator.py:_guion_to_audio_request."""
    return AudioRequest(
        hook=HookCtaInput(text=guion["hook"]["text"]),
        scenes=[SceneInput(scene_number=s["scene_number"], narration=s["narration"]) for s in guion["scenes"]],
        cta=HookCtaInput(text=guion["cta"]["text"]),
        idioma=guion["idioma"],
    )


def main():
    parser = argparse.ArgumentParser(description="Genera el audio (TTS) a partir de un guion.json.")
    parser.add_argument("guion", help="Ruta al guion.json (salida de cli/guion.py)")
    parser.add_argument("-o", "--output-dir", default="output_cli", help="Carpeta de salida (default: output_cli)")
    args = parser.parse_args()

    guion_data = load_json(args.guion)
    req = _guion_dict_to_audio_request(guion_data)

    print(f"Generando audio ({len(req.scenes)} escenas + hook)...")
    audio = generate_audio(req)

    output_dir = Path(args.output_dir)
    write_json(audio.model_dump(), output_dir / "audio.json")
    for seg in audio.segments:
        write_base64_file(seg.audio_base64, output_dir / "audio" / f"{seg.segment_id}.wav")

    total_seconds = sum(s.duration_seconds for s in audio.segments)
    print(f"\nListo -- {len(audio.segments)} segmentos, {total_seconds:.1f}s de audio en total.")


if __name__ == "__main__":
    main()
