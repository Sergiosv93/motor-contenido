"""
Módulo de guión -- reestructurado para ser una capa delgada de orquestación:

1. Carga los prompts DESDE ARCHIVOS EXTERNOS (prompts/guion_system_prompt.txt,
   prompts/guion_user_prompt_template.txt) -- ningún texto de instrucción
   para el modelo vive en este archivo .py. Lo único que hace este código
   con el texto de la plantilla es sustituir marcadores '{nombre}' por datos
   concretos de la petición (ver _fill_template) -- eso es relleno de datos,
   no autoría de prompt.
2. Llama a Gemini UNA SOLA VEZ por guión. Es una API de pago -- no hay
   reintentos automáticos ni "rondas de extensión" que vuelvan a llamar al
   modelo. Si la respuesta no es un JSON válido y completo, se levanta un
   error y el pipeline se detiene ahí -- no se gasta cuota extra
   intentando adivinar una corrección.
3. Todo el post-procesamiento (extraer el JSON del texto, validar que estén
   los campos requeridos, recalibrar la duración de cada escena según su
   narración real) es lógica LOCAL sobre la respuesta ya recibida -- no
   involucra llamadas nuevas al modelo.
"""

import json
import logging
import math
import os
import re
import time
from datetime import datetime

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI, HarmBlockThreshold, HarmCategory

from app.core.settings import load_settings, read_text_file
from app.modules.guion.models import GuionRequest, GuionResponse, HookCta, Scene

logger = logging.getLogger("motor-contenido.guion")

_llm = None
_loaded_model_name = None


class LLMGenerationError(Exception):
    """Cualquier problema con la respuesta del modelo (JSON inválido,
    incompleto, o campos faltantes). NO se reintenta automáticamente --
    llega tal cual hasta el router, que responde 502 y detiene el pipeline
    (ver app/modules/guion/router.py y app/orchestrator.py)."""
    pass


def is_loaded() -> bool:
    return _llm is not None


def load_model(settings: dict):
    """Crea el cliente de LangChain para Gemini. No hay VRAM ni proceso
    local -- el modelo vive en la nube, en la cuenta de Google del usuario.
    Se mantiene esta función (y unload_model) solo por compatibilidad de
    interfaz con el módulo de música (modo 'llm': llama load_model() /
    generate_plain_text() / unload_model() en ese orden).

    La clave de API se lee de la variable de entorno GEMINI_API_KEY
    (cargada desde el archivo .env vía python-dotenv en app/main.py) -- NUNCA
    se hardcodea ni se guarda en ningún archivo de configuración versionado.

    Filtros de seguridad de Gemini: se bajan explícitamente a BLOCK_NONE en
    las 4 categorías principales -- por defecto Gemini puede bloquear
    contenido de terror/misterio narrado aunque sea ficticio. Esto no
    desactiva TODOS los filtros de Google (hay una capa adicional a nivel de
    cuenta/API que no se controla por código)."""
    global _llm, _loaded_model_name

    model_name = settings["gemini_model"]
    if _llm is not None and _loaded_model_name == model_name:
        return

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Falta la variable de entorno GEMINI_API_KEY -- creá un archivo '.env' en la raíz del "
            "proyecto con la línea 'GEMINI_API_KEY=tu_clave_aqui' (ver .env.example)."
        )

    logger.info(f"Conectando con Gemini ('{model_name}') vía LangChain...")
    _llm = ChatGoogleGenerativeAI(
        model=model_name,
        google_api_key=api_key,
        max_output_tokens=settings.get("max_output_tokens", 8192),
        timeout=settings.get("request_timeout_seconds", 300),
        safety_settings={
            HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_NONE,
            HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_NONE,
        },
    )
    _loaded_model_name = model_name
    logger.info("Cliente de Gemini listo.")


def unload_model():
    """No hay nada que liberar (sin VRAM local) -- se mantiene por
    compatibilidad de interfaz. Limpia la referencia para forzar reconexión
    si cambia el modelo configurado entre llamadas."""
    global _llm, _loaded_model_name
    _llm = None
    _loaded_model_name = None


def _extract_json(text: str) -> dict:
    """Encuentra un objeto JSON *balanceado* dentro del texto y lo parsea,
    ignorando cualquier cosa que venga antes o después (Gemini suele
    envolver el JSON en markdown, ej. ```json ... ```, y a veces antepone
    una breve introducción en texto).

    Prueba varios puntos de inicio, no solo la primera '{' del texto:
    confirmado en un caso real que la primera '{' puede pertenecer a texto
    explicativo suelto ANTES del bloque JSON real (ej. una introducción que
    por casualidad contiene una llave), rompiendo la heurística ingenua de
    "la primera '{' es el inicio". Los candidatos se restringen a '{'
    seguida (tras espacio en blanco opcional) de una comilla doble -- fuerte
    señal de que ahí empieza un objeto JSON real con claves de tipo string,
    a diferencia de una llave suelta cualquiera.

    Para cada candidato, cuenta profundidad de llaves (respetando strings,
    para no contarlas dentro de un narration que por casualidad tenga '{' o
    '}' literales) hasta encontrar el cierre balanceado, e intenta parsear
    ese fragmento -- si falla, prueba el siguiente candidato. Esto es un
    parser de texto, no un prompt -- no envía nada al modelo."""
    candidates = [m.start() for m in re.finditer(r'\{\s*"', text)]
    if not candidates:
        first = text.find("{")
        candidates = [first] if first != -1 else []
    if not candidates:
        raise LLMGenerationError(f"No se encontró un bloque JSON en la respuesta: {text[:300]}")

    last_error = None
    for start in candidates:
        depth = 0
        in_string = False
        escape = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_string:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError as e:
                        last_error = e
                    break  # este candidato no dio JSON válido -- probar el siguiente

    raise LLMGenerationError(
        f"No se pudo extraer un JSON válido de la respuesta (se probaron {len(candidates)} punto(s) de "
        f"inicio). Último error: {last_error}. Guardé la respuesta completa en un archivo .log -- revisa el "
        f"log de arriba para la ruta exacta."
    )


_REQUIRED_SCENE_KEYS = ("scene_number", "narration", "visual_description", "estimated_duration_seconds")


def _is_valid_scene_dict(s: dict) -> bool:
    """Valida que una escena tenga los campos requeridos, no vacíos --
    protege contra JSON sintácticamente válido pero con contenido
    incompleto (ej. cortado por el límite de tokens de salida)."""
    if not all(k in s for k in _REQUIRED_SCENE_KEYS):
        return False
    if not isinstance(s.get("narration"), str) or not s["narration"].strip():
        return False
    if not isinstance(s.get("visual_description"), str) or not s["visual_description"].strip():
        return False
    if not isinstance(s.get("estimated_duration_seconds"), int) or s["estimated_duration_seconds"] <= 0:
        return False
    return True


def _validate_base_script(raw: dict) -> None:
    """Valida que el JSON tenga la estructura completa (título, hook,
    escenas, cta, cada uno con sus campos no vacíos). Si algo falta, levanta
    LLMGenerationError -- el router la convierte en un 502 y el pipeline se
    detiene ahí. NO reintenta ni corrige nada automáticamente (ver el
    docstring del módulo, arriba)."""
    if not raw.get("title_options"):
        raise LLMGenerationError("Falta 'title_options' o está vacío.")
    for field in ("hook", "cta"):
        item = raw.get(field)
        if not isinstance(item, dict) or not item.get("text", "").strip() or not item.get("visual_description", "").strip():
            raise LLMGenerationError(f"'{field}' incompleto o vacío.")
    scenes = raw.get("scenes")
    if not scenes:
        raise LLMGenerationError("'scenes' está vacío.")
    invalid = [s.get("scene_number", "?") for s in scenes if not _is_valid_scene_dict(s)]
    if invalid:
        raise LLMGenerationError(f"Escenas incompletas o con campos faltantes: {invalid}")


def _recalibrate_scene_durations(scenes: list, words_per_minute_es: float, min_duration_seconds: int = 5) -> None:
    """Ajusta 'estimated_duration_seconds' de cada escena para que sea
    honesto con la narración que REALMENTE tiene, en vez de confiar en lo
    que el modelo haya declarado -- mantiene el guion internamente
    consistente (el video queda bien sincronizado) sin necesidad de una
    llamada extra al modelo. Muta las escenas en el lugar."""
    words_per_second = words_per_minute_es / 60
    for scene in scenes:
        word_count = len(scene.get("narration", "").split())
        scene["estimated_duration_seconds"] = max(min_duration_seconds, round(word_count / words_per_second))


def _scene_expected_words(duration_seconds: int, words_per_minute_es: float) -> int:
    """Palabras esperadas para una duración dada, a un ritmo de habla --
    solo se usa para calcular los NÚMEROS que se insertan en la plantilla
    del prompt (ver build_prompts), no para validar ni rechazar nada."""
    return max(1, round(duration_seconds * (words_per_minute_es / 60)))


def _save_raw_response_debug(text: str) -> None:
    """Guarda la respuesta cruda de Gemini (el texto exacto de
    response.content, ANTES de intentar extraer JSON) en un archivo .log,
    siempre -- no depende de 'debug_mode' en settings_general.json, porque
    esto es diagnóstico de la conexión con el modelo, distinto del guardado
    opcional de resultados intermedios. Se guarda ANTES de intentar
    _extract_json, así que el archivo existe incluso si la extracción
    falla -- que es justo cuando más hace falta para diagnosticar."""
    from app.core.settings import resolve_path

    general = load_settings("general")
    debug_dir = resolve_path(general.get("debug_dir", "output/_debug")) / "gemini_raw"
    debug_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    path = debug_dir / f"gemini_response_{stamp}.log"
    path.write_text(text, encoding="utf-8")
    logger.info(f"[debug] Respuesta cruda de Gemini guardada en {path}")


def _extract_text_from_content(content) -> str:
    """El campo 'content' de la respuesta de LangChain NO siempre es un
    string plano -- confirmado en una respuesta real de gemini-3.6-flash,
    donde vino como una LISTA de bloques:
    [{'type': 'text', 'text': '...', 'extras': {'signature': '...'}}]
    (el 'extras.signature' es metadata de verificación de contenido de
    Gemini, no texto nuestro). Convertir esa lista entera con str() produce
    la representación de Python del diccionario completo -- corchetes,
    comillas simples, la firma criptográfica y todo -- en vez del texto real
    que necesitamos, que vive DENTRO de cada bloque bajo la clave 'text'.
    Esta función concatena solo el texto real de los bloques tipo 'text',
    ignorando cualquier otro tipo de bloque o metadata."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)
    return str(content)


def _run_generate(messages: list) -> str:
    """Una sola llamada a Gemini. Sin reintentos, sin streaming con corte
    manual, sin variar temperatura entre intentos (no hay 'entre intentos':
    solo se llama una vez). Si la llamada en sí falla (red, cuota, clave
    inválida, etc.), la excepción se propaga tal cual -- no se reintenta."""
    if _llm is None:
        raise RuntimeError("El modelo de guión aún no ha sido cargado.")

    start_time = time.monotonic()
    response = _llm.invoke(messages)
    elapsed = time.monotonic() - start_time

    text = _extract_text_from_content(response.content)
    usage = getattr(response, "usage_metadata", None) or {}
    output_tokens = usage.get("output_tokens")
    if output_tokens:
        tokens_per_second = output_tokens / elapsed if elapsed > 0 else 0.0
        logger.info(f"Generación terminada: {output_tokens} tokens en {elapsed:.1f}s (~{tokens_per_second:.2f} tokens/segundo)")
    else:
        logger.info(f"Generación terminada en {elapsed:.1f}s")

    return text



def generate_plain_text(system_prompt: str, user_prompt: str) -> str:
    """Una sola llamada a Gemini sin intentar extraer/parsear JSON -- se
    reutiliza el cliente ya conectado para tareas de texto corto, como
    redactar el prompt musical a partir del contexto del guión (módulo
    música, modo 'llm'). El llamador es responsable de
    load_model()/unload_model(). Sin reintentos."""
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    return _run_generate(messages).strip()


def _fill_template(template: str, values: dict) -> str:
    """Reemplaza SOLO los marcadores '{nombre}' que aparecen en 'values',
    dejando intacta cualquier otra '{' o '}' del texto -- a propósito NO usa
    str.format(), que trata CUALQUIER '{...}' como un marcador a rellenar.
    Si el prompt (archivo externo) incluye un ejemplo de JSON pegado directo
    en el texto, str.format() revienta con KeyError. Con reemplazo dirigido
    por nombre, ese texto se deja tal cual."""
    for key, value in values.items():
        template = template.replace("{" + key + "}", str(value))
    return template


def build_prompts(req: GuionRequest, settings: dict) -> tuple[str, str]:
    """Carga el system_prompt y el user_prompt_template DESDE ARCHIVOS
    (prompts/guion_system_prompt.txt, prompts/guion_user_prompt_template.txt
    -- rutas configurables en settings_guion.json). El único trabajo de esta
    función es calcular los NÚMEROS derivados de la petición (palabras
    objetivo, mínimo de escenas, palabras esperadas por duración de escena)
    y sustituirlos en los marcadores '{...}' de la plantilla del usuario --
    el contenido/redacción del prompt en sí vive 100% en esos archivos .txt,
    editables sin tocar este código."""
    system_prompt = read_text_file(settings["system_prompt_path"])
    user_template = read_text_file(settings["user_prompt_template_path"])

    duracion_minutos = req.duracion_minutos()
    words_per_minute_es = settings.get("words_per_minute_es", 150)
    target_words = duracion_minutos * words_per_minute_es
    scene_min = settings.get("scene_duration_seconds_min", 20)
    scene_max = settings.get("scene_duration_seconds_max", 90)
    avg_scene_seconds = (scene_min + scene_max) / 2
    min_scenes = max(1, math.ceil((duracion_minutos * 60) / avg_scene_seconds))

    user_prompt = _fill_template(user_template, dict(
        nicho=req.nicho,
        audiencia=req.audiencia,
        tema_del_video=req.tema_del_video,
        tono=req.tono,
        duracion_minutos=duracion_minutos,
        duracion_objetivo=req.duracion_objetivo,
        target_words=target_words,
        min_scenes=min_scenes,
        words_per_minute_es=words_per_minute_es,
        words_per_second=round(words_per_minute_es / 60, 2),
        words_for_scene_min=_scene_expected_words(scene_min, words_per_minute_es),
        words_for_scene_max=_scene_expected_words(scene_max, words_per_minute_es),
        words_for_60s=_scene_expected_words(60, words_per_minute_es),
        words_for_90s=_scene_expected_words(90, words_per_minute_es),
        idioma=req.idioma,
        cta=req.cta,
        instrucciones_especiales=req.instrucciones_especiales,
        scene_min=scene_min,
        scene_max=scene_max,
    ))
    return system_prompt, user_prompt


_SPANISH_CHARS = set("áéíóúñ¿¡ÁÉÍÓÚÑ")
_CTA_KEYWORDS = ("suscrib", "subscri", "coment", "síguenos", "siguenos", "dale like", "comparte este video")


def _check_redundant_cta_in_scenes(scenes: list) -> None:
    """Diagnóstico -- solo escribe un WARNING en el log, no llama al modelo
    ni cambia nada. Sirve para que el usuario revise manualmente el JSON de
    debug si aparece."""
    flagged = [s.scene_number for s in scenes if any(kw in s.narration.lower() for kw in _CTA_KEYWORDS)]
    if flagged:
        logger.warning(
            f"Posible CTA repetido dentro de escenas (no en el cta final): scene_number {flagged}. "
            f"Revisa esas escenas en el JSON de debug."
        )


def _check_visual_descriptions_english(hook: "HookCta", scenes: list, cta: "HookCta") -> None:
    """Diagnóstico -- solo escribe un WARNING en el log, no llama al modelo
    ni corrige nada automáticamente."""
    flagged = []
    for label, item in [("hook", hook), *[(f"scene_{s.scene_number}", s) for s in scenes], ("cta", cta)]:
        if any(ch in _SPANISH_CHARS for ch in item.visual_description):
            flagged.append(label)
    if flagged:
        logger.warning(
            f"'visual_description' con posible texto en español (no inglés) en: {', '.join(flagged)}. "
            f"Revisa que tu system_prompt/user_prompt_template exijan explícitamente inglés en el ESQUEMA "
            f"JSON (junto al campo, no solo en un párrafo aparte)."
        )


def _renumber_scenes_sequentially(raw: dict) -> dict:
    """Red de seguridad final: renumera TODAS las escenas 1..N en el orden
    en que quedaron, sin importar qué scene_number haya puesto el modelo --
    garantiza segment_id únicos para que imágenes/audio/edición nunca
    colisionen. No es una llamada al modelo, es reordenamiento local."""
    for i, scene in enumerate(raw.get("scenes", []), start=1):
        scene["scene_number"] = i
    return raw


def generate_script(req: GuionRequest) -> GuionResponse:
    """Orquesta la generación: UNA llamada a Gemini, parseo, validación
    estructural, recalibración de duraciones. Si algo falla, se levanta la
    excepción tal cual -- no hay reintento ni segunda llamada de ningún
    tipo. El pipeline se detiene ahí (ver router.py / orchestrator.py)."""
    settings = load_settings("guion")
    system_prompt, user_prompt = build_prompts(req, settings)

    words_per_minute_es = settings.get("words_per_minute_es", 150)
    target_words = req.duracion_minutos() * words_per_minute_es

    try:
        load_model(settings)
        logger.info(f"Generando guión | nicho='{req.nicho}' tema='{req.tema_del_video}' objetivo={target_words} palabras")
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        generated_text = _run_generate(messages)
        _save_raw_response_debug(generated_text)
        raw = _extract_json(generated_text)
        _validate_base_script(raw)
        _recalibrate_scene_durations(raw["scenes"], words_per_minute_es)
        raw = _renumber_scenes_sequentially(raw)
    finally:
        unload_model()

    scenes = [Scene(**s) for s in raw["scenes"]]
    hook = HookCta(**raw["hook"])
    cta = HookCta(**raw["cta"])
    word_count = sum(len(s.narration.split()) for s in scenes) + len(hook.text.split()) + len(cta.text.split())
    total_seconds = sum(s.estimated_duration_seconds for s in scenes)

    style_prompt = raw.get("style_prompt", "").strip() or settings.get("style_prompt_fallback", "")
    if not style_prompt:
        logger.warning(
            "El modelo no generó 'style_prompt' y no hay 'style_prompt_fallback' en settings_guion.json -- "
            "las imágenes van a usar el estilo fijo de settings_imagenes.json en su lugar."
        )
    if word_count < target_words * 0.7:
        logger.warning(
            f"El guion quedó en {word_count}/{target_words} palabras -- por debajo del objetivo. Esto ya no "
            f"se completa automáticamente (sin reintentos ni rondas de extensión). Si pasa seguido, ajusta "
            f"el system_prompt/user_prompt_template para pedir más desarrollo por escena."
        )

    _check_visual_descriptions_english(hook, scenes, cta)
    _check_redundant_cta_in_scenes(scenes)

    return GuionResponse(
        title_options=raw["title_options"],
        hook=hook,
        scenes=scenes,
        cta=cta,
        style_prompt=style_prompt,
        word_count=word_count,
        estimated_duration_minutes=round(total_seconds / 60, 2) if total_seconds else float(req.duracion_minutos()),
        idioma=req.idioma,
        raw_model=settings["gemini_model"],
    )
