"""
Bloqueo global de GPU/VRAM.

Todos los módulos que cargan un modelo de IA (guion, imagenes, audio, musica)
adquieren este lock ANTES de cargar su modelo y lo liberan (en un finally)
después de descargarlo. Como todos corren dentro del mismo proceso y comparten
una sola GPU de 8GB, esto evita que dos requests intenten tener dos modelos
cargados en VRAM al mismo tiempo -- si eso pasara, se dispararía un OOM.

subtitulos y edicion NO usan este lock porque no cargan modelos de IA
(subtitulos es determinista y edicion usa ffmpeg vía subprocess).
"""

import asyncio

gpu_lock = asyncio.Lock()
