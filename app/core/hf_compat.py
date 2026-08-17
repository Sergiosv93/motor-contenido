"""
Parche en tiempo de ejecución (NO toca archivos instalados, a diferencia de
scripts/patch_transformers_hub_pin.py) para un bug conocido y abierto de
transformers: huggingface/transformers#41813.

`AutoTokenizer.from_pretrained(...)` llama internamente a
`list_repo_templates(...)` para revisar si el repo del modelo tiene una
carpeta opcional `additional_chat_templates/` con plantillas de chat extra.
La inmensa mayoría de los modelos (incluido Qwen2.5-7B-Instruct) NO tiene esa
carpeta -- el Hub responde 404, y transformers debería interpretarlo como
"sin plantillas extra" y seguir, pero en las versiones actuales de
transformers ese 404 se propaga como
`huggingface_hub.errors.RemoteEntryNotFoundError` y revienta todo el
`from_pretrained`. Confirmado como un bug general (no específico de este
proyecto ni de la versión de huggingface_hub) -- ver el issue de arriba y
reportes idénticos con Llama-3.2, Qwen3-Embedding, etc.

Este módulo envuelve esa función para que, si falla por CUALQUIER motivo
relacionado con la búsqueda de esa carpeta opcional, se trate como "no hay
plantillas extra" (lista vacía) en vez de tumbar la generación del guión.
"""

import functools
import logging

logger = logging.getLogger("motor-contenido.hf_compat")

_applied = False


def apply():
    """Idempotente -- puede llamarse varias veces sin efecto secundario."""
    global _applied
    if _applied:
        return
    _applied = True

    try:
        import transformers.tokenization_utils_base as tub
    except ImportError:
        logger.debug("transformers no está instalado todavía -- nada que parchar.")
        return

    original = getattr(tub, "list_repo_templates", None)
    if original is None:
        # Esta versión de transformers no tiene esta función -- probablemente
        # ya no sufre este bug (o es una versión anterior a la feature).
        return

    @functools.wraps(original)
    def safe_list_repo_templates(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except Exception as e:
            logger.debug(
                f"list_repo_templates falló al buscar 'additional_chat_templates' "
                f"(tratado como 'no hay plantillas extra', ver huggingface/transformers#41813): {e}"
            )
            return []

    tub.list_repo_templates = safe_list_repo_templates
    logger.info(
        "Parche de compatibilidad aplicado: transformers.tokenization_utils_base.list_repo_templates "
        "(huggingface/transformers#41813)"
    )
