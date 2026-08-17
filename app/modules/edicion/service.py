from app.core.settings import load_settings, resolve_path
from app.modules.edicion.models import EdicionRequest, EdicionResponse
from app.modules.edicion.video_builder import build_video


def edit_video(req: EdicionRequest, run_id: str) -> EdicionResponse:
    config = load_settings("edicion")
    general = load_settings("general")
    output_dir = str(resolve_path(general["output_dir"]) / run_id / "video_final")

    result = build_video(
        audio_segments=req.audio.segments,
        images=req.images.images,
        subtitle_content=req.subtitles.subtitle_content if req.subtitles else None,
        subtitle_format=req.subtitles.output_format if req.subtitles else "srt",
        music_base64=req.music.audio_base64 if req.music else None,
        music_format=req.music.format if req.music else None,
        config=config,
        output_dir=output_dir,
        output_filename=req.output_filename,
    )
    return EdicionResponse(config_used=config, **result)
