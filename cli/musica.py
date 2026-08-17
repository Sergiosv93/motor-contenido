#!/usr/bin/env python3
"""
Genera la música de fondo de forma independiente, desde línea de comandos.

Uso:
    python cli/musica.py solicitud.json audio.json [-o output_dir]

Necesita DOS archivos distintos porque el prompt musical se arma
dinámicamente a partir del nicho/tono/tema/audiencia -- eso vive en
'solicitud.json' (el mismo JSON de entrada que le diste a cli/guion.py), NO
en guion.json (la respuesta del guión no repite esos campos). 'audio.json'
aporta las duraciones reales para saber cuánta música generar (o el clip
corto a ciclar, si 'loop_clip_duration_seconds' está activo en
settings_musica.json -- ver README).

Escribe 'musica.json' + 'musica.wav' (o el formato configurado) en el
directorio de salida.
"""

import argparse
from pathlib import Path

from _common import add_project_root_to_syspath, load_json, write_base64_file, write_json

add_project_root_to_syspath()

from app.modules.musica.models import AudioSegmentInfo, GuionContexto, MusicaRequest  # noqa: E402
from app.modules.musica.service import generate_music  # noqa: E402


def _build_request(solicitud: dict, audio: dict) -> MusicaRequest:
    return MusicaRequest(
        segments=[
            AudioSegmentInfo(
                segment_id=s["segment_id"], scene_number=s.get("scene_number"), duration_seconds=s["duration_seconds"]
            )
            for s in audio["segments"]
        ],
        guion=GuionContexto(
            nicho=solicitud["nicho"], tono=solicitud["tono"],
            tema_del_video=solicitud["tema_del_video"], audiencia=solicitud["audiencia"],
        ),
    )


def main():
    parser = argparse.ArgumentParser(description="Genera música de fondo a partir de solicitud.json + audio.json.")
    parser.add_argument("solicitud", help="Ruta al solicitud.json original (nicho/tono/tema_del_video/audiencia)")
    parser.add_argument("audio", help="Ruta al audio.json (salida de cli/audio.py)")
    parser.add_argument("-o", "--output-dir", default="output_cli", help="Carpeta de salida (default: output_cli)")
    args = parser.parse_args()

    solicitud_data = load_json(args.solicitud)
    audio_data = load_json(args.audio)
    req = _build_request(solicitud_data, audio_data)

    print("Generando música de fondo...")
    musica = generate_music(req)

    output_dir = Path(args.output_dir)
    write_json(musica.model_dump(), output_dir / "musica.json")
    write_base64_file(musica.audio_base64, output_dir / "musica" / f"musica.{musica.format}")

    print(f"\nListo -- {musica.duration_seconds:.1f}s generados. Prompt usado: {musica.prompt_used[:100]}...")


if __name__ == "__main__":
    main()
