#!/usr/bin/env python3
"""
Genera los subtítulos de forma independiente, desde línea de comandos.

Uso:
    python cli/subtitulos.py guion.json audio.json [-o output_dir]

Combina el TEXTO del guión con las DURACIONES REALES del audio (los
subtítulos necesitan ambos -- ver README) -- igual que hace el orquestador
internamente al correr el pipeline completo.

Escribe 'subtitulos.json' + el archivo .srt/.vtt en el directorio de salida.
"""

import argparse
from pathlib import Path

from _common import add_project_root_to_syspath, load_json, write_json, write_text_file

add_project_root_to_syspath()

from app.modules.subtitulos.models import (  # noqa: E402
    AudioSegmentInfo,
    HookCtaInput,
    SceneNarrationInput,
    SubtitulosRequest,
)
from app.modules.subtitulos.service import generate_subtitles  # noqa: E402


def _build_request(guion: dict, audio: dict) -> SubtitulosRequest:
    """Mismo mapeo que app/orchestrator.py:_guion_audio_to_subtitulos_request."""
    return SubtitulosRequest(
        hook=HookCtaInput(text=guion["hook"]["text"]),
        scenes=[SceneNarrationInput(scene_number=s["scene_number"], narration=s["narration"]) for s in guion["scenes"]],
        cta=HookCtaInput(text=guion["cta"]["text"]),
        segments=[
            AudioSegmentInfo(
                segment_id=s["segment_id"], scene_number=s.get("scene_number"), duration_seconds=s["duration_seconds"]
            )
            for s in audio["segments"]
        ],
    )


def main():
    parser = argparse.ArgumentParser(description="Genera subtítulos a partir de guion.json + audio.json.")
    parser.add_argument("guion", help="Ruta al guion.json")
    parser.add_argument("audio", help="Ruta al audio.json (salida de cli/audio.py)")
    parser.add_argument("-o", "--output-dir", default="output_cli", help="Carpeta de salida (default: output_cli)")
    args = parser.parse_args()

    guion_data = load_json(args.guion)
    audio_data = load_json(args.audio)
    req = _build_request(guion_data, audio_data)

    print("Generando subtítulos...")
    subtitulos = generate_subtitles(req)

    output_dir = Path(args.output_dir)
    write_json(subtitulos.model_dump(), output_dir / "subtitulos.json")
    write_text_file(subtitulos.subtitle_content, output_dir / "subtitulos" / f"subtitulos.{subtitulos.output_format}")

    print(f"\nListo -- {len(subtitulos.segments)} segmentos, {subtitulos.total_duration_seconds:.1f}s totales.")


if __name__ == "__main__":
    main()
