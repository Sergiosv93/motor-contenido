#!/usr/bin/env python3
"""
Genera las imágenes de forma independiente, desde línea de comandos.

Uso:
    python cli/imagenes.py guion.json [-o output_dir]

'guion.json' es la salida de cli/guion.py (o del endpoint /guion/generar-guion) --
usa 'hook', 'scenes', 'cta' y 'style_prompt' de ahí; cualquier otro campo del
JSON se ignora.

Escribe 'imagenes.json' + un archivo de imagen por escena (hook.webp,
scene_1.webp, ..., cta.webp) en el directorio de salida.
"""

import argparse
from pathlib import Path

from _common import add_project_root_to_syspath, load_json, write_base64_file, write_json

add_project_root_to_syspath()

from app.modules.imagenes.models import HookCtaInput, ImagenesRequest, SceneInput  # noqa: E402
from app.modules.imagenes.service import generate_images  # noqa: E402


def _guion_dict_to_imagenes_request(guion: dict) -> ImagenesRequest:
    """Mismo mapeo que app/orchestrator.py:_guion_to_imagenes_request --
    'style_prompt' (guión) se pasa como 'style_images_prompt' (imágenes)."""
    return ImagenesRequest(
        hook=HookCtaInput(visual_description=guion["hook"]["visual_description"]),
        scenes=[
            SceneInput(scene_number=s["scene_number"], visual_description=s["visual_description"])
            for s in guion["scenes"]
        ],
        cta=HookCtaInput(visual_description=guion["cta"]["visual_description"]),
        style_images_prompt=guion.get("style_prompt"),
    )


def main():
    parser = argparse.ArgumentParser(description="Genera las imágenes a partir de un guion.json.")
    parser.add_argument("guion", help="Ruta al guion.json (salida de cli/guion.py)")
    parser.add_argument("-o", "--output-dir", default="output_cli", help="Carpeta de salida (default: output_cli)")
    args = parser.parse_args()

    guion_data = load_json(args.guion)
    req = _guion_dict_to_imagenes_request(guion_data)

    print(f"Generando {len(req.scenes) + 2} imágenes (hook + {len(req.scenes)} escenas + cta)...")
    imagenes = generate_images(req)

    output_dir = Path(args.output_dir)
    write_json(imagenes.model_dump(), output_dir / "imagenes.json")
    for img in imagenes.images:
        write_base64_file(img.image_base64, output_dir / "imagenes" / f"{img.segment_id}.{img.format}")

    print(f"\nListo -- {len(imagenes.images)} imágenes generadas con '{imagenes.model_used}'.")


if __name__ == "__main__":
    main()
