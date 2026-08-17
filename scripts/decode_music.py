"""
Decodifica manualmente el JSON de respuesta de /musica/generar-musica a un
archivo de audio real (.ogg/.wav). (Si guardar_archivos.musica=true en
settings_general.json, el motor ya guarda esto automáticamente en
output/<run_id>/musica/.)

Uso:
    python scripts/decode_music.py response_music.json
    python scripts/decode_music.py response_music.json --output musica_fondo.ogg
"""

import argparse
import base64
import json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("json_path", help="Ruta al JSON de respuesta del módulo de música")
    parser.add_argument("--output", default=None, help="Ruta de salida (default: music.<formato>)")
    args = parser.parse_args()

    with open(args.json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    output_path = args.output or f"music.{data['format']}"
    audio_bytes = base64.b64decode(data["audio_base64"])
    with open(output_path, "wb") as f:
        f.write(audio_bytes)

    print(f"Guardado: {output_path}")
    print(f"Duración: {data['duration_seconds']}s, {data['size_bytes'] / 1024 / 1024:.2f}MB")
    print(f"Prompt usado: {data.get('prompt_used', '(no incluido)')}")


if __name__ == "__main__":
    main()
