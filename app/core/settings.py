"""
Carga de configuración del motor.

Todo el motor lee su configuración de archivos JSON dentro de config/ (uno
por funcionalidad, más settings_general.json). No se usan archivos .env ni
variables de entorno para configuración de negocio -- solo CONFIG_DIR y
PROJECT_ROOT se pueden ajustar por variable de entorno para despliegues
(ej. Docker), ya que no son "configuración de negocio" sino ubicación de
archivos dentro del contenedor.

Los settings se releen en cada petición (archivos pequeños, costo
despreciable) para poder editarlos sin reiniciar el motor -- mismo criterio
que ya usaban los agentes originales con su config/default_config.json.
"""

import json
import os
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(os.getenv("PROJECT_ROOT", Path(__file__).resolve().parents[2]))
CONFIG_DIR = Path(os.getenv("CONFIG_DIR", PROJECT_ROOT / "config"))

_SETTINGS_FILES = {
    "general": "settings_general.json",
    "guion": "settings_guion.json",
    "imagenes": "settings_imagenes.json",
    "audio": "settings_audio.json",
    "subtitulos": "settings_subtitulos.json",
    "musica": "settings_musica.json",
    "edicion": "settings_edicion.json",
}


class SettingsError(Exception):
    pass


def _read_json(path: Path) -> dict:
    if not path.is_file():
        raise SettingsError(
            f"No se encontró el archivo de configuración '{path}'. "
            f"Verifica que exista en config/ o ajusta CONFIG_DIR."
        )
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_settings(module: str) -> dict:
    """module: 'general' | 'guion' | 'imagenes' | 'audio' | 'subtitulos' | 'musica' | 'edicion'"""
    if module not in _SETTINGS_FILES:
        raise SettingsError(f"Módulo de configuración desconocido: '{module}'")
    return _read_json(CONFIG_DIR / _SETTINGS_FILES[module])


def resolve_path(relative_path: str) -> Path:
    """Resuelve una ruta indicada en un settings_*.json relativa a PROJECT_ROOT.
    Si ya es absoluta, se respeta tal cual."""
    p = Path(relative_path)
    return p if p.is_absolute() else PROJECT_ROOT / p


@lru_cache(maxsize=8)
def read_text_file(relative_path: str) -> str:
    """Lee un archivo de texto (prompts/*.txt) referenciado desde un settings_*.json.
    Cacheado en memoria por ruta -- si editas el .txt, reinicia el motor o borra
    la caché con clear_text_cache() (evita relecturas de disco en cada request,
    ya que los prompts no cambian tan seguido como los settings_*.json)."""
    path = resolve_path(relative_path)
    if not path.is_file():
        raise SettingsError(f"No se encontró el archivo de texto '{path}'.")
    return path.read_text(encoding="utf-8")


def clear_text_cache():
    read_text_file.cache_clear()
