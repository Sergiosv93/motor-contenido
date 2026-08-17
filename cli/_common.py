"""
Utilidades compartidas por los scripts CLI (cli/guion.py, cli/imagenes.py,
etc.) -- cargar JSON de entrada, escribir JSON/archivos de salida. A
diferencia de app/core/debug_store.py (que solo guarda si 'debug_mode' y los
flags de settings_general.json están activos, pensado para el servidor
FastAPI), estos escritores SIEMPRE guardan lo que se les pide -- correr un
script por CLI ya es, en sí mismo, una acción explícita del usuario pidiendo
ese archivo.
"""

import base64
import json
import sys
from pathlib import Path


def load_json(path: str) -> dict:
    p = Path(path)
    if not p.is_file():
        print(f"Error: no se encontró el archivo '{path}'", file=sys.stderr)
        sys.exit(1)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error: '{path}' no es un JSON válido -- {e}", file=sys.stderr)
        sys.exit(1)


def write_json(data: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  Guardado: {path}")
    return path


def write_base64_file(b64_data: str, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(base64.b64decode(b64_data))
    print(f"  Guardado: {path}")
    return path


def write_text_file(text: str, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"  Guardado: {path}")
    return path


def add_project_root_to_syspath():
    """Cada script cli/*.py necesita importar el paquete 'app' -- esto
    funciona sin importar desde qué carpeta se invoque el script (ej.
    'python cli/guion.py ...' desde la raíz del proyecto, o
    'python guion.py ...' parado dentro de cli/).

    También aplica acá el parche de compatibilidad de
    'app/core/hf_compat.py' (bug real confirmado: huggingface/transformers
    #41813, 'additional_chat_templates' 404) -- normalmente se aplica una
    sola vez al arrancar 'app/main.py' (el servidor), pero los scripts de
    cli/ NUNCA importan app/main.py (solo los módulos puntuales que
    necesitan, ej. app.modules.audio.service), así que el parche nunca se
    activaba al correr por CLI y el bug volvía a aparecer -- confirmado en
    una corrida real de 'cli/audio.py'. Se aplica acá, centralizado, para
    que TODOS los scripts CLI queden protegidos automáticamente sin tener
    que repetir la llamada en cada uno."""
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    from app.core import hf_compat

    hf_compat.apply()
