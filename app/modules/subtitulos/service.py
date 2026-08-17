from app.core.settings import load_settings
from app.modules.subtitulos.models import SegmentSubtitleResult, SubtitulosRequest, SubtitulosResponse
from app.modules.subtitulos.subtitle_builder import build_word_timeline, cues_to_srt, cues_to_vtt, group_into_cues


def _build_units(req: SubtitulosRequest, available_segment_ids: set[str]) -> list[tuple[str, int | None, str]]:
    """El hook y cada escena SIEMPRE deben tener audio (si faltan, es un bug
    real que vale la pena que siga fallando fuerte). El cta es distinto: es
    OPCIONAL en el audio -- 'include_cta: false' en settings_audio.json es
    una preferencia de estilo válida (cierre mudo/solo visual, ver README),
    no un error. Por eso el cta solo se agrega a las unidades de subtítulos
    si de verdad hay un segmento de audio para él -- mismo criterio que ya
    usa 'edicion/video_builder.py' (arma sus unidades a partir de los
    segmentos de audio que existen de verdad, no asumiendo que el cta
    siempre está)."""
    units: list[tuple[str, int | None, str]] = [("hook", None, req.hook.text)]
    for scene in sorted(req.scenes, key=lambda s: s.scene_number):
        units.append((f"scene_{scene.scene_number}", scene.scene_number, scene.narration))
    if "cta" in available_segment_ids:
        units.append(("cta", None, req.cta.text))
    return units


def generate_subtitles(req: SubtitulosRequest) -> SubtitulosResponse:
    settings = load_settings("subtitulos")
    audio_by_id = {seg.segment_id: seg for seg in req.segments}
    units = _build_units(req, set(audio_by_id.keys()))

    missing = [seg_id for seg_id, _, _ in units if seg_id not in audio_by_id]
    if missing:
        raise ValueError(
            f"Faltan duraciones de audio (campo 'segments') para: {missing}. "
            f"Verifica que el JSON de audio esté combinado en el request."
        )

    all_cues: list[dict] = []
    segment_results: list[SegmentSubtitleResult] = []
    offset = 0.0

    for segment_id, scene_number, text in units:
        duration = audio_by_id[segment_id].duration_seconds
        timeline = build_word_timeline(
            text=text, duration_seconds=duration,
            sentence_pause=settings["sentence_pause_seconds"], comma_pause=settings["comma_pause_seconds"],
            max_pause_ratio=settings.get("max_pause_ratio", 0.4),
        )
        cues = group_into_cues(
            timeline, max_chars_per_line=settings["max_chars_per_line"],
            max_lines=settings["max_lines_per_cue"], min_cue_duration=settings["min_cue_duration_seconds"],
        )
        for cue in cues:
            cue["start"] += offset
            cue["end"] += offset

        segment_results.append(
            SegmentSubtitleResult(
                segment_id=segment_id, scene_number=scene_number, cue_count=len(cues),
                start_offset_seconds=round(offset, 3), end_offset_seconds=round(offset + duration, 3),
            )
        )
        all_cues.extend(cues)
        offset += duration + settings["gap_between_segments_seconds"]

    output_format = settings["output_format"]
    subtitle_content = cues_to_srt(all_cues) if output_format == "srt" else cues_to_vtt(all_cues)

    return SubtitulosResponse(
        subtitle_content=subtitle_content, output_format=output_format, segments=segment_results,
        total_duration_seconds=round(offset, 3), config_used=settings,
    )
