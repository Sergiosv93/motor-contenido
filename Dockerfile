# Motor de Contenido para Redes Sociales -- imagen unificada.
#
# Antes: 6 imágenes Docker separadas, cada una descargando su propia copia de
# torch+CUDA (~2.6GB) y del resto de librerías compartidas. Ahora: una sola
# imagen, una sola instalación de cada librería.
#
# Se fija Python 3.11 (no 3.13) para todo el motor: es la versión que exigía
# el agente de audio original (qwen-tts / Qwen3-TTS), y es una base más
# probada para el resto del stack de ML (diffusers, etc.) que 3.13, que aún
# es reciente para ese ecosistema.
FROM python:3.11-slim

WORKDIR /code

# Paquetes de sistema:
# - ffmpeg: usado por el módulo de edición (incluye libass para subtítulos "quemados")
# - libsndfile1: requerido por soundfile/librosa (audio y música)
# - sox + libsox-fmt-all: requeridos por qwen-tts para procesar el audio de referencia
# - git: requerido para instalar diffusers desde código fuente (AceStepPipeline)
# - curl: para descargar el binario precompilado de llama.cpp (módulo de guión)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libsndfile1 \
    sox \
    libsox-fmt-all \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Torch + torchvision + torchaudio del MISMO índice cu128, en la MISMA capa --
# deben coincidir en versión/ABI. Si se instalan por separado (ej. torchaudio
# como dependencia transitiva de qwen-tts desde PyPI normal) el binario
# compilado no es compatible con este build de torch y falla al cargar.
# NOTA: esto ya NO afecta al módulo de guión (usa llama.cpp, no torch) -- solo
# a imágenes/audio/música, que sí siguen usando torch+diffusers/transformers.
RUN pip install --no-cache-dir torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY ./scripts ./scripts

# transformers trae un chequeo de versión que exige huggingface_hub<1.0 --
# esta línea le quita ese techo (ver scripts/patch_transformers_hub_pin.py y
# README) para poder instalar la versión que diffusers (main) realmente
# necesita, sin que transformers falle al importar.
RUN python scripts/patch_transformers_hub_pin.py

# AceStepPipeline (música) aún no está en un release estable de diffusers en
# PyPI -- se instala desde el repo oficial de Hugging Face (fuente confiable).
# Esta misma instalación de diffusers cubre también SDXL-Turbo (imágenes).
RUN pip install --no-cache-dir git+https://github.com/huggingface/diffusers.git

# huggingface_hub: versión única para todo el motor, la que diffusers (main)
# necesita. Se instala DESPUÉS de parchar transformers (paso anterior) y
# DESPUÉS de diffusers (que también la pediría, pero fijamos el rango exacto
# aquí para que quede explícito y no dependa de qué versión resolvió pip).
RUN pip install --no-cache-dir "huggingface_hub>=1.23.0,<2.0"

# llama-server (backend del módulo de guión) -- binario oficial precompilado
# de llama.cpp con CUDA, NO un paquete pip (ver README, sección "Backend de
# guión: llama.cpp en vez de transformers", sobre por qué se abandonó
# compilar llama-cpp-python: falló de forma consistente en GPUs Blackwell en
# Windows -- en Linux/Docker no hemos visto el mismo problema, pero usar el
# binario oficial evita depender de que compilar funcione en cualquier caso).
#
# ⚠️ La URL de abajo es ILUSTRATIVA -- el nombre exacto del asset (número de
# build, sufijo de versión de CUDA) cambia con cada release. Antes de buildear
# esta imagen, entra a https://github.com/ggml-org/llama.cpp/releases/latest
# y copia el link real del asset "Ubuntu x64 (CUDA 12)" (o el que corresponda
# a tu CUDA), reemplazando la URL de este RUN.
RUN curl -L -o /tmp/llama-server.tar.gz \
    "https://github.com/ggml-org/llama.cpp/releases/latest/download/<REEMPLAZAR-CON-EL-ASSET-REAL>.tar.gz" \
    && mkdir -p /code/llama-cpp-cuda \
    && tar -xzf /tmp/llama-server.tar.gz -C /code/llama-cpp-cuda \
    && rm /tmp/llama-server.tar.gz
# Ajusta "llama_server_exe" en config/settings_guion.json a la ruta real
# dentro de esa carpeta (varía según cómo empaquete cada release) -- revisa
# con `docker run --rm <imagen> find /code/llama-cpp-cuda -name "llama-server"`.

COPY ./app ./app
COPY ./config ./config
COPY ./prompts ./prompts

# voices/ NO se copia con contenido de ejemplo -- los WAV+TXT de referencia de
# voz son responsabilidad del usuario (ver voices/README.md) y se montan como
# volumen en docker-compose.yml para no tener que reconstruir la imagen cada
# vez que se cambia de voz.
RUN mkdir -p /code/voices /code/output

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
