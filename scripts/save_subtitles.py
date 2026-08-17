"""
Guarda el 'subtitle_content' de la respuesta de /subtitulos/generar-subtitulos
en un archivo .srt/.vtt real -- aquí no hace falta decodificar base64 (es
texto plano). (Si guardar_archivos.subtitulos=true en settings_general.json,
el motor ya guarda esto automáticamente en output/<run_id>/subtitulos/.)

Uso:
    python scripts/save_subtitles.py response_subtitles.json
    python scripts/save_subtitles.py response_subtitles.json --output mi_video.srt
"""

import argparse
import json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("json_path", help="Ruta al JSON de respuesta del módulo de subtítulos")
    parser.add_argument("--output", default=None, help="Ruta de salida (default: subtitles.<formato>)")
    args = parser.parse_args()

    with open(args.json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    output_path = args.output or f"subtitles.{data['output_format']}"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(data["subtitle_content"])

    print(f"Guardado: {output_path}")
    print(f"Duración total: {data['total_duration_seconds']}s, {len(data['segments'])} segmentos")


if __name__ == "__main__":
    main()
