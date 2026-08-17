import gc
import importlib
import io
import logging

import torch
from PIL import Image

from app.core.settings import load_settings
from app.modules.imagenes.models import ImagenesRequest, ImageResult, ImagenesResponse

logger = logging.getLogger("motor-contenido.imagenes")

_pipeline = None
_loaded_model_id = None
_loaded_pipeline_class = None


def _resolve_pipeline_class(class_name: str):
    """Importa la clase de pipeline por nombre desde el paquete 'diffusers'.

    A propósito NO se usa 'AutoPipelineForText2Image': esa clase obliga a
    diffusers a importar TODOS los pipelines registrados (incluyendo módulos
    de video como 'anyflow') solo para armar su tabla de auto-detección, y
    algunos de esos módulos no registrados necesitan una versión de
    huggingface_hub más nueva de la que este motor puede usar (transformers
    exige huggingface_hub<1.0 -- ver README). Importar la clase puntual (ej.
    'StableDiffusionXLPipeline') solo dispara la carga de ESE pipeline."""
    diffusers_module = importlib.import_module("diffusers")
    try:
        return getattr(diffusers_module, class_name)
    except AttributeError as e:
        raise RuntimeError(
            f"La clase de pipeline '{class_name}' no existe en la versión de diffusers instalada. "
            f"Revisa 'pipeline_class' en settings_imagenes.json -- para encontrar la clase correcta "
            f"de un modelo, mira el campo '_class_name' de su model_index.json en Hugging Face."
        ) from e


def load_model(settings: dict):
    """SDXL-Turbo (2.6B params) cabe en fp16 sin cuantización (~6GB) -- no
    necesita bitsandbytes ni offload, a diferencia de modelos más grandes
    como FLUX. Import perezoso de diffusers: no se carga al iniciar el proceso.

    'variant' (ej. "fp16") es opcional y configurable -- el repo oficial de
    Hugging Face publica esa variante, pero si descargaste el modelo tú mismo
    (ej. con snapshot_download apuntando a model_id como ruta local) puede que
    solo tengas los pesos en precisión completa. En ese caso, pon
    "variant": null en settings_imagenes.json para no pedir una variante que
    no existe en disco."""
    global _pipeline, _loaded_model_id, _loaded_pipeline_class

    model_id = settings["model_id"]
    pipeline_class_name = settings.get("pipeline_class", "StableDiffusionXLPipeline")
    if _pipeline is not None and _loaded_model_id == model_id and _loaded_pipeline_class == pipeline_class_name:
        return

    PipelineClass = _resolve_pipeline_class(pipeline_class_name)

    logger.info(f"Cargando modelo de imágenes '{model_id}' ({pipeline_class_name}) en VRAM...")
    variant = settings.get("variant") or None
    kwargs = {"torch_dtype": torch.float16}
    if variant:
        kwargs["variant"] = variant
    _pipeline = PipelineClass.from_pretrained(model_id, **kwargs)
    _loaded_model_id = model_id
    _loaded_pipeline_class = pipeline_class_name

    if torch.cuda.is_available():
        _pipeline.to("cuda")
        logger.info(f"Modelo cargado. VRAM asignada: {torch.cuda.memory_allocated() / 1e9:.2f} GB")
    else:
        _pipeline.to("cpu")


def unload_model():
    global _pipeline, _loaded_model_id, _loaded_pipeline_class
    if _pipeline is None:
        return

    logger.info("Liberando modelo de imágenes de VRAM...")
    del _pipeline
    _pipeline = None
    _loaded_model_id = None
    _loaded_pipeline_class = None

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.synchronize()
        logger.info(f"VRAM liberada. VRAM asignada ahora: {torch.cuda.memory_allocated() / 1e9:.2f} GB")


def _resolve_dimensions(settings: dict) -> tuple[int, int]:
    ratio_key = settings["default_aspect_ratio"]
    preset = settings["aspect_ratios"].get(ratio_key)
    if preset is None:
        available = ", ".join(settings["aspect_ratios"].keys())
        raise ValueError(f"default_aspect_ratio '{ratio_key}' no existe. Disponibles: {available}")
    return preset["width"], preset["height"]


def _build_units(req: ImagenesRequest) -> list[tuple[str, int | None, str]]:
    units: list[tuple[str, int | None, str]] = [("hook", None, req.hook.visual_description)]
    for scene in sorted(req.scenes, key=lambda s: s.scene_number):
        units.append((f"scene_{scene.scene_number}", scene.scene_number, scene.visual_description))
    units.append(("cta", None, req.cta.visual_description))
    return units


def _generate_one(
    visual_description: str, style_prompt: str, width: int, height: int, num_inference_steps: int,
    seed: int | None, image_format: str, image_quality: int,
    guidance_scale: float = 0.0, negative_prompt: str | None = None,
) -> tuple[bytes, int]:
    if _pipeline is None:
        raise RuntimeError("El modelo de imágenes aún no ha sido cargado.")

    # El estilo va primero: en modelos de difusión los primeros tokens del prompt
    # pesan más -- así se mantiene consistencia visual aunque cada escena varíe mucho.
    prompt = f"{style_prompt}, {visual_description}"

    generator = None
    if seed is not None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        generator = torch.Generator(device=device).manual_seed(seed)

    # guidance_scale y negative_prompt son configurables (ver
    # settings_imagenes.json) -- SDXL-Turbo (el modelo por defecto) es
    # "timestep-distilled" y espera guidance_scale=0.0 (CFG desactivado);
    # con guidance_scale=0.0, un negative_prompt no tiene efecto real (el
    # mecanismo de CFG que lo usa está apagado). Si cambias 'model_id' a un
    # SDXL normal (ej. stabilityai/stable-diffusion-xl-base-1.0, más lento
    # pero de mayor fidelidad), subí guidance_scale a algo como 5.0-8.0 y
    # ahí sí negative_prompt entra en juego -- ver README, sección
    # "Parámetros de calidad de imágenes".
    call_kwargs = dict(
        prompt=prompt, width=width, height=height, num_inference_steps=num_inference_steps,
        guidance_scale=guidance_scale, generator=generator,
    )
    if negative_prompt:
        call_kwargs["negative_prompt"] = negative_prompt

    image: Image.Image = _pipeline(**call_kwargs).images[0]

    buffer = io.BytesIO()
    save_kwargs = {}
    if image_format in ("webp", "jpeg"):
        save_kwargs["quality"] = image_quality
    if image_format == "jpeg":
        image = image.convert("RGB")

    image.save(buffer, format=image_format.upper(), **save_kwargs)
    image_bytes = buffer.getvalue()
    return image_bytes, len(image_bytes)


def generate_images(req: ImagenesRequest) -> ImagenesResponse:
    import base64

    settings = load_settings("imagenes")
    width, height = _resolve_dimensions(settings)
    # El estilo viene del guión (dinámico por video, según nicho/tono) si se
    # mandó -- si no (ej. llamando este endpoint suelto, sin pasar por el
    # guión), cae al valor fijo de settings_imagenes.json como respaldo.
    style_prompt = req.style_images_prompt or settings["style_prompt"]
    params = {
        "style_prompt": style_prompt,
        "width": width,
        "height": height,
        "num_inference_steps": settings["num_inference_steps"],
        "guidance_scale": settings.get("guidance_scale", 0.0),
        "negative_prompt": settings.get("negative_prompt"),
        "seed": settings.get("seed"),
        "image_format": settings["image_format"],
        "image_quality": settings["image_quality"],
    }

    units = _build_units(req)
    results: list[ImageResult] = []

    try:
        load_model(settings)
        for segment_id, scene_number, visual_description in units:
            logger.info(f"Generando imagen | segment_id={segment_id}")
            image_bytes, size_bytes = _generate_one(
                visual_description=visual_description,
                style_prompt=params["style_prompt"], width=width, height=height,
                num_inference_steps=params["num_inference_steps"], seed=params["seed"],
                image_format=params["image_format"], image_quality=params["image_quality"],
                guidance_scale=params["guidance_scale"], negative_prompt=params["negative_prompt"],
            )
            results.append(
                ImageResult(
                    segment_id=segment_id, scene_number=scene_number,
                    image_base64=base64.b64encode(image_bytes).decode("utf-8"),
                    width=width, height=height, format=params["image_format"], size_bytes=size_bytes,
                )
            )
    finally:
        unload_model()

    return ImagenesResponse(
        images=results, scene_count=len(req.scenes), model_used=settings["model_id"], config_used=params
    )
