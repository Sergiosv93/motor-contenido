"""
Guardado opcional de JSON intermedios y archivos multimedia de cada módulo,
controlado ÚNICAMENTE por config/settings_general.json (debug_mode,
guardar_json.*, guardar_archivos.*). Nada de esto está hardcodeado: si
debug_mode es false, o el flag del módulo específico es false, no se escribe
nada a disco (el motor sigue funcionando igual, solo se salta el guardado).
"""

import base64
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.core.settings import load_settings, resolve_path

logger = logging.getLogger("motor-contenido")


def new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"{stamp}_{uuid.uuid4().hex[:6]}"


def _general():
    return load_settings("general")


def output_dir_for_run(run_id: str) -> Path:
    general = _general()
    base = resolve_path(general["output_dir"])
    run_dir = base / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def save_json(module: str, run_id: str, data: dict) -> None:
    """Guarda el JSON de salida de un módulo en output/_debug/<run_id>/<module>.json
    si debug_mode y guardar_json.<module> están habilitados en settings_general.json."""
    general = _general()
    if not general.get("debug_mode", False):
        return
    if not general.get("guardar_json", {}).get(module, False):
        return

    debug_dir = resolve_path(general["debug_dir"]) / run_id
    debug_dir.mkdir(parents=True, exist_ok=True)
    path = debug_dir / f"{module}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    logger.info(f"[debug] JSON de '{module}' guardado en {path}")


def save_media_base64(module: str, run_id: str, filename: str, base64_data: str) -> Path | None:
    """Decodifica y guarda un archivo binario (imagen/audio/musica) en
    output/<run_id>/<module>/<filename>, si guardar_archivos.<module> está habilitado."""
    general = _general()
    if not general.get("guardar_archivos", {}).get(module, False):
        return None

    module_dir = output_dir_for_run(run_id) / module
    module_dir.mkdir(parents=True, exist_ok=True)
    path = module_dir / filename
    with open(path, "wb") as f:
        f.write(base64.b64decode(base64_data))
    logger.info(f"[debug] Archivo de '{module}' guardado en {path}")
    return path


def save_media_text(module: str, run_id: str, filename: str, text_data: str) -> Path | None:
    """Igual que save_media_base64 pero para contenido de texto plano (ej. .srt/.vtt)."""
    general = _general()
    if not general.get("guardar_archivos", {}).get(module, False):
        return None

    module_dir = output_dir_for_run(run_id) / module
    module_dir.mkdir(parents=True, exist_ok=True)
    path = module_dir / filename
    with open(path, "w", encoding="utf-8") as f:
        f.write(text_data)
    logger.info(f"[debug] Archivo de '{module}' guardado en {path}")
    return path
