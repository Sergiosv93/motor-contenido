"""
Parche: quita el techo "<1.0" que `transformers` le exige a `huggingface_hub`
en su chequeo de versiones al importar.

Por qué existe este script (ver README, sección "diffusers desde git"):
`diffusers` instalado desde git main necesita huggingface_hub>=1.23,<2.0 --
no solo para AceStepPipeline (música), sino en su módulo base
`pipeline_utils.py`, del que heredan TODOS sus pipelines (incluido
SDXL-Turbo). `transformers` en cambio sigue fijando huggingface_hub<1.0 en un
chequeo interno de versión que corre al importar el paquete -- un límite que
la propia comunidad de transformers está pidiendo relajar
(huggingface/transformers issue #42670, sin resolver a la fecha). Ese chequeo
es una validación de versión, no una incompatibilidad real conocida: las
funciones que usa este motor (AutoTokenizer, AutoModelForCausalLM,
BitsAndBytesConfig) dependen de APIs de huggingface_hub que llevan años
estables y siguen existiendo en la v1.

Este script quita ese techo directamente del archivo instalado de
transformers, para poder usar UNA sola versión de huggingface_hub
(>=1.23,<2.0) en todo el motor, en vez de tener guión por un lado y
imágenes/música por otro peleándose por versiones incompatibles.

Uso (una sola vez, después de instalar/actualizar transformers):
    python scripts/patch_transformers_hub_pin.py

Es idempotente: si ya no encuentra el techo "<1.0", no hace nada y no falla.

Si después de correr este script y actualizar huggingface_hub ves un error
DISTINTO a un ImportError de versión (algo que sugiera que una función de
huggingface_hub realmente cambió de nombre/firma), avisa -- en ese caso el
camino sería pinnear diffusers a un commit específico en vez de este parche.
"""

import re
import sys

try:
    import transformers.dependency_versions_table as dvt
except ImportError:
    print("No se encontró 'transformers' instalado -- instala requirements.txt primero.")
    sys.exit(1)

path = dvt.__file__

with open(path, "r", encoding="utf-8") as f:
    content = f.read()

# Busca la línea del dict `deps` para huggingface-hub, ej.:
#   "huggingface-hub": "huggingface-hub>=0.34.0,<1.0",
# y le quita el tope ",<1.0" (o el que tenga), dejando solo el mínimo.
pattern = re.compile(r'("huggingface-hub":\s*"huggingface-hub>=[0-9.]+)(,<[0-9.]+)(")')
new_content, count = pattern.subn(r"\1\3", content)

if count == 0:
    print(f"No se encontró un techo de versión para 'huggingface-hub' en {path}.")
    print("Puede que ya esté parchado, o que esta versión de transformers use otro formato.")
    print("Revisa manualmente ese archivo si el ImportError de huggingface_hub sigue apareciendo.")
    sys.exit(0)

with open(path, "w", encoding="utf-8") as f:
    f.write(new_content)

print(f"OK: se quitó el techo de versión de 'huggingface-hub' en {path}")
print("Ahora puedes instalar huggingface_hub>=1.23.0,<2.0 sin que transformers falle al importar.")
