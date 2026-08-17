"""
Corre esto DESPUÉS de cualquier 'pip install -r requirements.txt' (incluida
la primera vez) -- combina los 2 pasos que dejan 'huggingface_hub' en la
versión correcta para que transformers Y diffusers convivan sin pelear
entre sí (ver README, sección "diffusers desde git", para la explicación
completa de por qué hace falta esto en vez de fijarlo directo en
requirements.txt).

Uso:
    python scripts/fix_huggingface_hub_version.py
"""

import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent


def run(cmd: list[str], description: str):
    print(f"\n>>> {description}")
    print(f"    {' '.join(cmd)}")
    result = subprocess.run(cmd)
    if result.returncode != 0:
        print(f"\n❌ Falló: {description}. Revisa el error de arriba.")
        sys.exit(1)


if __name__ == "__main__":
    run(
        [sys.executable, str(SCRIPT_DIR / "patch_transformers_hub_pin.py")],
        "Quitando el techo '<1.0' que transformers le exige a huggingface_hub...",
    )
    run(
        [sys.executable, "-m", "pip", "install", "huggingface_hub>=1.23.0,<2.0", "--force-reinstall"],
        "Reinstalando huggingface_hub en el rango que diffusers necesita...",
    )
    print("\n✅ Listo. huggingface_hub está en la versión correcta para transformers + diffusers.")
