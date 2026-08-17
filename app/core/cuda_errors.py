"""
Detecta el caso específico de "CUDA error: device-side assert triggered"
(típicamente por un tensor de probabilidades con NaN/Inf durante el muestreo
de generate()). Una vez que este error ocurre, el contexto de CUDA del
proceso queda inválido para el resto de su vida -- cualquier llamada CUDA
posterior en el MISMO proceso (incluso liberar memoria) también falla. No
hay forma de recuperarse sin reiniciar el proceso de uvicorn por completo.

Este módulo solo ayuda a dar un mensaje de error claro y accionable cuando
esto pasa, en vez de un traceback críptico repetido en cada request
siguiente hasta que alguien reinicie manualmente.
"""

_CUDA_POISON_MARKERS = (
    "device-side assert triggered",
    "cuda error",
)


def is_cuda_context_poisoned(exc: BaseException) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _CUDA_POISON_MARKERS)


CUDA_POISON_MESSAGE = (
    "Error de CUDA irrecuperable ('device-side assert triggered'). Esto suele deberse a que los logits "
    "del modelo se volvieron NaN/Inf durante el muestreo -- un problema conocido combinando float16 con "
    "cuantización 4-bit (ver README, sección de errores de CUDA). El contexto de CUDA de este proceso "
    "quedó inválido: TENÉS QUE REINICIAR uvicorn (Ctrl+C y volver a correrlo) -- reintentar sin reiniciar "
    "no va a funcionar, va a seguir fallando con el mismo error. Si acabas de cambiar 'compute_dtype' a "
    "bfloat16 en settings_guion.json, este reinicio ya debería incluir el arreglo."
)
