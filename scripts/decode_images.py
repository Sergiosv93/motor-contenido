"""
Decodifica manualmente el JSON de respuesta de /imagenes/generar-imagenes a
archivos de imagen reproducibles -- Swagger no muestra imágenes embebidas en
base64 directamente. (Si guardar_archivos.imagenes=true en
settings_general.json, el motor ya guarda estos archivos automáticamente en
output/<run_id>/imagenes/ -- este script es para cuando copias el JSON a mano.)

Uso:
    python scripts/decode_images.py response_images.json
    python scripts/decode_images.py response_images.json --outdir mis_imagenes
"""

import argparse
import base64
import json
import os


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("json_path", help="Ruta al JSON de respuesta del módulo de imágenes")
    parser.add_argument("--outdir", default="images_output", help="Carpeta de salida (default: images_output)")
    args = parser.parse_args()

    with open(args.json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    os.makedirs(args.outdir, exist_ok=True)

    for img in data["images"]:
        image_bytes = base64.b64decode(img["image_base64"])
        filename = f"{img['segment_id']}.{img['format']}"
        path = os.path.join(args.outdir, filename)
        with open(path, "wb") as f:
            f.write(image_bytes)
        print(f"{filename}: {img['width']}x{img['height']}, {img['size_bytes'] / 1024:.1f}KB -> {path}")

    print(f"\n{len(data['images'])} imágenes guardadas en '{args.outdir}/'")


if __name__ == "__main__":
    main()
