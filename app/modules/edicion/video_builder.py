import base64
import logging
import os
import shutil
import subprocess
import tempfile

logger = logging.getLogger("motor-contenido.edicion")


def _write_base64_file(b64_data: str, path: str):
    with open(path, "wb") as f:
        f.write(base64.b64decode(b64_data))


def _build_units(audio_segments, images) -> list[dict]:
    """Ordena hook -> escenas (por scene_number) -> cta, cruzando audio+imagen por segment_id."""
    images_by_id = {img.segment_id: img for img in images}

    def sort_key(seg):
        if seg.segment_id == "hook":
            return (0, 0)
        if seg.segment_id == "cta":
            return (2, 0)
        return (1, seg.scene_number or 0)

    ordered_segments = sorted(audio_segments, key=sort_key)

    units = []
    missing = []
    for seg in ordered_segments:
        img = images_by_id.get(seg.segment_id)
        if img is None:
            missing.append(seg.segment_id)
            continue
        units.append({"segment_id": seg.segment_id, "audio": seg, "image": img})

    if missing:
        raise ValueError(
            f"Faltan imágenes para los segmentos: {missing}. "
            f"Verifica que 'images' traiga un segment_id por cada uno de 'audio.segments'."
        )
    return units


def _zoompan_filter(duration: float, fps: int, width: int, height: int, zoom_intensity: float, index: int) -> str:
    num_frames = max(int(round(duration * fps)), 1)
    increment = (zoom_intensity - 1.0) / num_frames
    return (
        f"[{index}:v]scale={width * 2}x{height * 2},"
        f"zoompan=z='min(zoom+{increment:.8f},{zoom_intensity})':"
        f"d={num_frames}:s={width}x{height}:fps={fps},"
        f"format=yuv420p[v{index}]"
    )


def _build_video_filter_chain(units: list[dict], config: dict, width: int, height: int) -> tuple[str, str]:
    """Arma la cadena de filtros zoompan + xfade entre imágenes consecutivas.

    BUG REAL corregido acá: el 'offset' de cada xfade (el instante en que
    arranca la transición) usaba la fórmula 'cumulative - i*t' -- un patrón
    común en tutoriales de ffmpeg, pero pensado para clips SIN el padding
    extra que este código sí le agrega a cada imagen no-última
    (render_duration = duración_real + t, ver _zoompan_filter). Esa fórmula
    hacía que la transición a la SIGUIENTE imagen arrancara cada vez más
    temprano (el error se acumula con cada escena) -- confirmado: para 3
    escenas de 10s con t=0.7s, la 2da transición arrancaba en 18.6s cuando
    la narración real de la 2da escena recién termina a los 20s. Resultado
    visible: la imagen salta a la siguiente escena mientras la narración de
    la escena actual todavía se está reproduciendo.

    La fórmula correcta, derivada de la semántica real de xfade (offset es
    relativo al timeline YA ACUMULADO de 'prev_label', que a su vez incluye
    el padding ya consumido por transiciones anteriores, no al timeline de
    audio crudo): cada transición arranca justo donde termina la narración
    REAL (no el padding) de la escena anterior. Ver README, sección
    "Bug real: imágenes adelantándose a la narración", para la derivación
    completa con números concretos."""
    fps = config["fps"]
    zoom_intensity = config["zoom_intensity"]
    t = config["transition_duration_seconds"]
    style = config["transition_style"]

    n = len(units)
    filters = []
    durations = [u["audio"].duration_seconds for u in units]

    for i, u in enumerate(units):
        render_duration = durations[i] + (t if i < n - 1 else 0.0)
        filters.append(_zoompan_filter(render_duration, fps, width, height, zoom_intensity, i))

    if n == 1:
        return ";\n".join(filters), "v0", durations[0]

    offset = durations[0]
    prev_label = "v0"
    out_label = "v0"
    for i in range(1, n):
        out_label = f"vx{i}"
        filters.append(f"[{prev_label}][v{i}]xfade=transition={style}:duration={t:.3f}:offset={offset:.3f}[{out_label}]")
        prev_label = out_label
        if i < n - 1:
            offset += t + durations[i]

    # La cadena de transiciones agrega 'padding' que la duración cruda de
    # audio (suma de todas las narraciones) no contempla -- ver el
    # docstring de arriba. El video combinado real mide
    # sum(duraciones) + max(n-2, 0) * t, no solo sum(duraciones). Usar la
    # duración cruda como límite final (-t en build_video) cortaría ese
    # padding DESDE EL FINAL del video -- como la última escena no lleva
    # padding propio, ese corte le robaría contenido real a la última
    # escena. Se devuelve la duración total correcta para que build_video
    # la use en el '-t' final, en vez de recalcularla mal ahí.
    total_video_duration = sum(durations) + max(n - 2, 0) * t
    return ";\n".join(filters), prev_label, total_video_duration


def build_video(
    audio_segments, images, subtitle_content: str | None, subtitle_format: str,
    music_base64: str | None, music_format: str | None, config: dict,
    output_dir: str, output_filename: str | None,
) -> dict:
    """Orquesta todo: escribe temporales, arma el comando ffmpeg, lo corre, y
    devuelve metadata del video final. Lanza RuntimeError con el stderr real
    de ffmpeg si algo falla, para poder depurar con el error concreto."""
    units = _build_units(audio_segments, images)
    width, height = units[0]["image"].width, units[0]["image"].height

    fps = config["fps"]
    zoom_intensity = config["zoom_intensity"]
    music_volume = config["music_volume"]
    subtitles_enabled = config["subtitles_enabled"]

    workdir = tempfile.mkdtemp(prefix="edicion-")
    try:
        for i, u in enumerate(units):
            img_path = os.path.join(workdir, f"img_{i}.{u['image'].format}")
            _write_base64_file(u["image"].image_base64, img_path)
            u["image_path"] = img_path

        audio_paths = []
        for i, u in enumerate(units):
            audio_path = os.path.join(workdir, f"audio_{i}.wav")
            _write_base64_file(u["audio"].audio_base64, audio_path)
            audio_paths.append(audio_path)

        concat_list_path = os.path.join(workdir, "audio_concat.txt")
        with open(concat_list_path, "w", encoding="utf-8") as f:
            for p in audio_paths:
                f.write(f"file '{p}'\n")

        narration_path = os.path.join(workdir, "narration.wav")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_list_path, "-c", "copy", narration_path],
            check=True, capture_output=True, text=True,
        )

        music_path = None
        if music_base64:
            music_path = os.path.join(workdir, f"music.{music_format or 'wav'}")
            _write_base64_file(music_base64, music_path)

        subtitle_path = None
        if subtitle_content and subtitles_enabled:
            subtitle_path = os.path.join(workdir, f"subtitles.{subtitle_format}")
            with open(subtitle_path, "w", encoding="utf-8") as f:
                f.write(subtitle_content)

        video_filters, video_out_label, video_output_duration = _build_video_filter_chain(units, config, width, height)

        final_video_label = video_out_label
        subtitle_filter = ""
        if subtitle_path:
            style = (
                f"FontSize={config['subtitle_font_size']},"
                f"PrimaryColour={config['subtitle_font_color']},"
                f"OutlineColour={config['subtitle_outline_color']}"
            )
            escaped_path = subtitle_path.replace("\\", "/").replace(":", "\\:")
            subtitle_filter = f";[{video_out_label}]subtitles='{escaped_path}':force_style='{style}'[vout]"
            final_video_label = "vout"

        filter_complex = video_filters + subtitle_filter

        cmd = ["ffmpeg", "-y"]
        for u in units:
            cmd += ["-loop", "1", "-framerate", str(fps), "-i", u["image_path"]]
        cmd += ["-i", narration_path]
        narration_input_index = len(units)

        if music_path:
            # '-stream_loop -1' repite el archivo de música indefinidamente
            # como entrada -- combinado con '-t video_output_duration' en la
            # salida (más abajo), esto cicla la música las veces que hagan
            # falta y trunca la última repetición exactamente donde termina
            # el video, sin necesidad de calcular repeticiones a mano en
            # Python. Funciona igual de bien si 'music_path' ya cubre toda
            # la duración del video (en ese caso, sencillamente nunca llega
            # a repetirse una segunda vez) como si es un clip corto pensado
            # para ciclarse (ver 'loop_clip_duration_seconds' en
            # settings_musica.json / musica/service.py) -- por eso se aplica
            # siempre, sin condicionarlo a ningún flag de configuración acá.
            cmd += ["-stream_loop", "-1", "-i", music_path]
            music_input_index = narration_input_index + 1
            audio_filter = (
                f"[{narration_input_index}:a]volume={config['narration_volume']}[an];"
                f"[{music_input_index}:a]volume={music_volume}[am];"
                f"[an][am]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
            filter_complex += ";" + audio_filter
            audio_out_label = "aout"
        else:
            audio_out_label = f"{narration_input_index}:a"

        cmd += ["-filter_complex", filter_complex]
        cmd += ["-map", f"[{final_video_label}]", "-map", f"[{audio_out_label}]" if music_path else f"[{narration_input_index}:a]"]
        cmd += ["-t", f"{video_output_duration:.3f}"]
        cmd += ["-c:v", config["video_codec"], "-crf", str(config["video_crf"]), "-preset", config["video_preset"]]
        cmd += ["-c:a", config["audio_codec"], "-b:a", config["audio_bitrate"]]
        cmd += ["-r", str(fps), "-pix_fmt", "yuv420p"]

        os.makedirs(output_dir, exist_ok=True)
        filename = output_filename or f"video_{next(tempfile._get_candidate_names())}.mp4"
        if not filename.endswith(".mp4"):
            filename += ".mp4"
        output_path = os.path.join(output_dir, filename)
        cmd += [output_path]

        logger.info(f"Ejecutando ffmpeg ({len(units)} imágenes, {video_output_duration:.1f}s)...")
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg falló (código {result.returncode}):\n{result.stderr[-4000:]}")

        size_bytes = os.path.getsize(output_path)

        return {
            "video_path": output_path, "duration_seconds": round(video_output_duration, 3),
            "width": width, "height": height, "fps": fps, "size_bytes": size_bytes,
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
