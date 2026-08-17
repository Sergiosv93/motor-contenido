#!/usr/bin/env python3
"""
Arma el video final de forma independiente, desde línea de comandos.

Uso:
    python cli/edicion.py imagenes.json audio.json [--subtitulos subtitulos.json] [--musica musica.json] [-o output_dir] [--filename nombre]

'imagenes.json' y 'audio.json' son obligatorios (salida de cli/imagenes.py y
cli/audio.py). Subtítulos y música son opcionales -- se puede armar un video
sin ellos, igual que en el pipeline completo (ver EdicionRequest en
app/modules/edicion/models.py).

Escribe el .mp4 final en el directorio de salida.
"""

import argparse
from pathlib import Path

from _common import add_project_root_to_syspath, load_json

add_project_root_to_syspath()

from app.modules.edicion.models import (  # noqa: E402
    AudioInput, AudioSegmentInput, EdicionRequest, ImageInput, ImagesInput, MusicInput, SubtitlesInput,
)
from app.modules.edicion.video_builder import build_video  # noqa: E402
from app.core.settings import load_settings  # noqa: E402


def _build_request(imagenes: dict, audio: dict, subtitulos: dict | None, musica: dict | None, filename: str | None) -> EdicionRequest:
    return EdicionRequest(
        audio=AudioInput(segments=[AudioSegmentInput(**s) for s in audio["segments"]]),
        images=ImagesInput(images=[ImageInput(**i) for i in imagenes["images"]]),
        subtitles=SubtitlesInput(
            subtitle_content=subtitulos["subtitle_content"], output_format=subtitulos["output_format"]
        ) if subtitulos else None,
        music=MusicInput(
            audio_base64=musica["audio_base64"], duration_seconds=musica["duration_seconds"],
            sample_rate=musica["sample_rate"], format=musica["format"],
        ) if musica else None,
        output_filename=filename,
    )


def main():
    parser = argparse.ArgumentParser(description="Arma el video final a partir de los JSON de cada módulo.")
    parser.add_argument("imagenes", help="Ruta al imagenes.json (salida de cli/imagenes.py)")
    parser.add_argument("audio", help="Ruta al audio.json (salida de cli/audio.py)")
    parser.add_argument("--subtitulos", default=None, help="Ruta al subtitulos.json (opcional)")
    parser.add_argument("--musica", default=None, help="Ruta al musica.json (opcional)")
    parser.add_argument("-o", "--output-dir", default="output_cli", help="Carpeta de salida (default: output_cli)")
    parser.add_argument("--filename", default=None, help="Nombre del archivo final, sin ruta (opcional)")
    args = parser.parse_args()

    imagenes_data = load_json(args.imagenes)
    audio_data = load_json(args.audio)
    subtitulos_data = load_json(args.subtitulos) if args.subtitulos else None
    musica_data = load_json(args.musica) if args.musica else None

    req = _build_request(imagenes_data, audio_data, subtitulos_data, musica_data, args.filename)
    config = load_settings("edicion")

    print(
        f"Armando video ({len(req.images.images)} imágenes"
        f"{', con subtítulos' if req.subtitles else ''}{', con música' if req.music else ''})..."
    )
    result = build_video(
        audio_segments=req.audio.segments,
        images=req.images.images,
        subtitle_content=req.subtitles.subtitle_content if req.subtitles else None,
        subtitle_format=req.subtitles.output_format if req.subtitles else "srt",
        music_base64=req.music.audio_base64 if req.music else None,
        music_format=req.music.format if req.music else None,
        config=config,
        output_dir=str(Path(args.output_dir) / "video_final"),
        output_filename=req.output_filename,
    )

    print(f"\nListo -- video final: {result['video_path']}")
    print(f"  Duración: {result['duration_seconds']:.1f}s | {result['width']}x{result['height']} @ {result['fps']}fps")


if __name__ == "__main__":
    main()
