"""
Decodifica manualmente el JSON de respuesta de /audio/generar-audio a
archivos WAV reproducibles. (Si guardar_archivos.audio=true en
settings_general.json, el motor ya guarda estos archivos automáticamente en
output/<run_id>/audio/.)

Uso:
    python scripts/decode_audio.py response_audio.json
    python scripts/decode_audio.py response_audio.json --outdir mis_audios
"""

import argparse
import base64
import json
import os


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("json_path", help="Ruta al JSON de respuesta del módulo de audio")
    parser.add_argument("--outdir", default="audio_output", help="Carpeta de salida (default: audio_output)")
    args = parser.parse_args()

    with open(args.json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    os.makedirs(args.outdir, exist_ok=True)

    for seg in data["segments"]:
        audio_bytes = base64.b64decode(seg["audio_base64"])
        filename = f"{seg['segment_id']}.wav"
        path = os.path.join(args.outdir, filename)
        with open(path, "wb") as f:
            f.write(audio_bytes)
        print(f"{filename}: {seg['duration_seconds']}s, {seg['sample_rate']}Hz -> {path}")

    print(f"\n{len(data['segments'])} audios guardados en '{args.outdir}/'")


if __name__ == "__main__":
    main()
