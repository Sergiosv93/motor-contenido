#!/usr/bin/env python3
"""
Genera el guión de forma independiente, desde línea de comandos.

Uso:
    python cli/guion.py solicitud.json [-o output_dir]

'solicitud.json' debe tener el JSON de entrada general del motor: nicho,
audiencia, tema_del_video, tono, duracion_objetivo, idioma, cta,
instrucciones_especiales (mismo formato que el body de POST /generar-video
o de POST /guion/generar-guion -- ver README).

Escribe 'guion.json' en el directorio de salida (por defecto: ./output_cli/).
Usa la configuración de config/settings_guion.json tal como está, sin
parámetros extra por línea de comandos -- todo lo que no es contenido del
video vive en ese archivo, no en el CLI.
"""

import argparse
from pathlib import Path

from _common import add_project_root_to_syspath, load_json, write_json

add_project_root_to_syspath()

from app.modules.guion.models import GuionRequest  # noqa: E402
from app.modules.guion.service import generate_script  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Genera el guión desde un JSON de solicitud.")
    parser.add_argument("solicitud", help="Ruta al JSON con nicho/audiencia/tema_del_video/etc.")
    parser.add_argument("-o", "--output-dir", default="output_cli", help="Carpeta de salida (default: output_cli)")
    args = parser.parse_args()

    data = load_json(args.solicitud)
    req = GuionRequest(**data)

    print(f"Generando guión | nicho='{req.nicho}' tema='{req.tema_del_video}'...")
    guion = generate_script(req)

    output_dir = Path(args.output_dir)
    write_json(guion.model_dump(), output_dir / "guion.json")
    print(f"\nListo -- {len(guion.scenes)} escenas, {guion.word_count} palabras, ~{guion.estimated_duration_minutes} min.")


if __name__ == "__main__":
    main()
