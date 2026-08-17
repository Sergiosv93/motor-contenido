"""
Motor de subtítulos sin IA/ASR: como el texto y el audio los generamos
nosotros mismos (guión -> TTS), no hace falta transcribir nada -- solo
estimar CUÁNDO se dice cada palabra dentro de una duración total conocida.

Heurística: el tiempo se reparte proporcional a la longitud de cada palabra
(palabras más largas tardan más en decirse), con pausas extra después de
puntuación de cierre de oración (. ! ?) y de pausa media (, ; :).
"""

SENTENCE_ENDERS = {".", "!", "?"}
PAUSE_CHARS = {",", ";", ":"}


def _trailing_punct_pause(word: str, sentence_pause: float, comma_pause: float) -> float:
    stripped = word.rstrip("\"'”’)»")
    if not stripped:
        return 0.0
    last = stripped[-1]
    if last in SENTENCE_ENDERS:
        return sentence_pause
    if last in PAUSE_CHARS:
        return comma_pause
    return 0.0


def build_word_timeline(
    text: str, duration_seconds: float, sentence_pause: float, comma_pause: float, max_pause_ratio: float
) -> list[dict]:
    words = text.split()
    if not words or duration_seconds <= 0:
        return []

    pauses = [_trailing_punct_pause(w, sentence_pause, comma_pause) for w in words]
    total_pause = sum(pauses)

    max_pause_budget = duration_seconds * max_pause_ratio
    if total_pause > max_pause_budget and total_pause > 0:
        scale = max_pause_budget / total_pause
        pauses = [p * scale for p in pauses]
        total_pause = max_pause_budget

    speaking_time = max(duration_seconds - total_pause, duration_seconds * 0.3)
    weights = [len(w) + 1 for w in words]
    total_weight = sum(weights)

    timeline = []
    t = 0.0
    for word, weight, pause in zip(words, weights, pauses):
        word_duration = speaking_time * (weight / total_weight)
        start, end = t, t + word_duration
        timeline.append({"word": word, "start": start, "end": end})
        t = end + pause

    if timeline and timeline[-1]["end"] > duration_seconds:
        scale = duration_seconds / timeline[-1]["end"]
        for item in timeline:
            item["start"] *= scale
            item["end"] *= scale

    return timeline


def group_into_cues(timeline: list[dict], max_chars_per_line: int, max_lines: int, min_cue_duration: float) -> list[dict]:
    max_chars = max_chars_per_line * max_lines
    cues: list[dict] = []
    current: list[dict] = []
    current_chars = 0

    def flush():
        nonlocal current, current_chars
        if not current:
            return
        start, end = current[0]["start"], current[-1]["end"]
        if end - start < min_cue_duration:
            end = start + min_cue_duration
        cues.append({"start": start, "end": end, "text": " ".join(w["word"] for w in current)})
        current, current_chars = [], 0

    for item in timeline:
        added_len = len(item["word"]) + (1 if current else 0)
        if current_chars + added_len > max_chars and current:
            flush()
        current.append(item)
        current_chars += added_len

    flush()
    return cues


def format_srt_timestamp(seconds: float) -> str:
    seconds = max(seconds, 0)
    total_ms = round(seconds * 1000)
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_vtt_timestamp(seconds: float) -> str:
    return format_srt_timestamp(seconds).replace(",", ".")


def cues_to_srt(cues: list[dict]) -> str:
    lines = []
    for i, cue in enumerate(cues, start=1):
        lines.append(str(i))
        lines.append(f"{format_srt_timestamp(cue['start'])} --> {format_srt_timestamp(cue['end'])}")
        lines.append(cue["text"])
        lines.append("")
    return "\n".join(lines)


def cues_to_vtt(cues: list[dict]) -> str:
    lines = ["WEBVTT", ""]
    for cue in cues:
        lines.append(f"{format_vtt_timestamp(cue['start'])} --> {format_vtt_timestamp(cue['end'])}")
        lines.append(cue["text"])
        lines.append("")
    return "\n".join(lines)
