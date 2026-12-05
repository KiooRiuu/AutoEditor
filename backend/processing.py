"""AutoEditor – Video processing engine.

All heavy lifting is done via FFmpeg subprocess calls.
Subtitles use faster-whisper when available.
"""

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

# ---------------------------------------------------------------------------
# Path & Environment auto-configuration
# ---------------------------------------------------------------------------
_BASE_DIR = Path(__file__).resolve().parent.parent
_CANDIDATE_PATHS = [
    _BASE_DIR / "bin",
    _BASE_DIR / "ffmpeg" / "bin",
    _BASE_DIR / "ffmpeg",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages",
]

for _cand in _CANDIDATE_PATHS:
    if _cand.is_dir():
        # Also check immediate subdirs if it's the winget packages directory
        if "WinGet" in str(_cand):
            for _sub in _cand.glob("**/ffmpeg.exe"):
                _bin_dir = str(_sub.parent)
                if _bin_dir not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = f"{_bin_dir};{os.environ.get('PATH', '')}"
        else:
            _cand_str = str(_cand)
            if _cand_str not in os.environ.get("PATH", ""):
                os.environ["PATH"] = f"{_cand_str};{os.environ.get('PATH', '')}"


# ---------------------------------------------------------------------------
# Faster-whisper (optional)
# ---------------------------------------------------------------------------
try:
    from faster_whisper import WhisperModel  # type: ignore

    _WHISPER_AVAILABLE = True
except ImportError:
    _WHISPER_AVAILABLE = False

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def is_ffmpeg_installed() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _check_ffmpeg():
    if not is_ffmpeg_installed():
        raise RuntimeError(
            "FFmpeg o FFprobe no están instalados o no se encuentran en el PATH del sistema. "
            "Instálalos con 'winget install Gyan.FFmpeg' o agrégalos a las variables de entorno."
        )


def _run_ff(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    """Run an FFmpeg/FFprobe command and return the result."""
    _check_ffmpeg()
    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"FFmpeg command failed (rc={result.returncode}):\n"
            f"  cmd: {' '.join(cmd)}\n"
            f"  stderr: {result.stderr[:2000]}"
        )
    return result


def _tmp_path(temp_dir: str, suffix: str = ".mp4") -> str:
    os.makedirs(temp_dir, exist_ok=True)
    return os.path.join(temp_dir, f"{uuid.uuid4().hex}{suffix}")


# ---------------------------------------------------------------------------
# 1. Media info
# ---------------------------------------------------------------------------

def get_media_info(file_path: str) -> dict:
    """Return dict with duration, width, height, fps, has_audio, has_video, codec."""
    result = _run_ff([
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        file_path,
    ])
    data = json.loads(result.stdout)

    info: dict = {
        "duration": 0.0,
        "width": 0,
        "height": 0,
        "fps": 30.0,
        "has_audio": False,
        "has_video": False,
        "codec": "",
    }

    fmt = data.get("format", {})
    info["duration"] = float(fmt.get("duration", 0))

    for s in data.get("streams", []):
        codec_type = s.get("codec_type", "")
        if codec_type == "video" and not info["has_video"]:
            info["has_video"] = True
            info["width"] = int(s.get("width", 0))
            info["height"] = int(s.get("height", 0))
            info["codec"] = s.get("codec_name", "")
            r_frame_rate = s.get("r_frame_rate", "30/1")
            try:
                num, den = r_frame_rate.split("/")
                info["fps"] = round(float(num) / float(den), 3) if float(den) else 30.0
            except Exception:
                info["fps"] = 30.0
        elif codec_type == "audio":
            info["has_audio"] = True

    return info


# ---------------------------------------------------------------------------
# 2. Remove silence
# ---------------------------------------------------------------------------

def remove_silence(
    input_path: str,
    output_path: str,
    threshold_db: float = -35,
    min_duration: float = 0.5,
    callback=None,
) -> str:
    if callback:
        callback(5, "remove_silence", "Detecting silent segments…")

    # Step 1 – detect silence
    detect = _run_ff([
        "ffmpeg", "-i", input_path,
        "-af", f"silencedetect=noise={threshold_db}dB:d={min_duration}",
        "-f", "null", "-",
    ], check=False)

    stderr = detect.stderr

    # Step 2 – parse silence_start / silence_end
    starts = [float(m) for m in re.findall(r"silence_start:\s*([\d.]+)", stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([\d.]+)", stderr)]

    media = get_media_info(input_path)
    total_dur = media["duration"]

    if not starts:
        # No silence detected – copy as-is
        shutil.copy2(input_path, output_path)
        if callback:
            callback(100, "remove_silence", "No silence detected")
        return output_path

    # Step 3 – build non-silent segments
    segments: list[tuple[float, float]] = []
    pos = 0.0
    for i, s_start in enumerate(starts):
        if s_start > pos:
            segments.append((pos, s_start))
        if i < len(ends):
            pos = ends[i]
        else:
            pos = total_dur
    if pos < total_dur:
        segments.append((pos, total_dur))

    if not segments:
        shutil.copy2(input_path, output_path)
        if callback:
            callback(100, "remove_silence", "All audio is silence")
        return output_path

    if callback:
        callback(30, "remove_silence", f"Found {len(segments)} non-silent segments")

    # Step 4 – trim + concat via filter_complex
    n = len(segments)
    filter_parts: list[str] = []
    for i, (seg_start, seg_end) in enumerate(segments):
        dur = seg_end - seg_start
        filter_parts.append(
            f"[0:v]trim=start={seg_start}:duration={dur},setpts=PTS-STARTPTS[v{i}];"
        )
        if media["has_audio"]:
            filter_parts.append(
                f"[0:a]atrim=start={seg_start}:duration={dur},asetpts=PTS-STARTPTS[a{i}];"
            )

    concat_in_v = "".join(f"[v{i}]" for i in range(n))
    if media["has_audio"]:
        concat_in_a = "".join(f"[a{i}]" for i in range(n))
        filter_parts.append(
            f"{concat_in_v}{concat_in_a}concat=n={n}:v=1:a=1[outv][outa]"
        )
        map_args = ["-map", "[outv]", "-map", "[outa]"]
    else:
        filter_parts.append(
            f"{concat_in_v}concat=n={n}:v=1:a=0[outv]"
        )
        map_args = ["-map", "[outv]"]

    filter_complex = "".join(filter_parts)

    if callback:
        callback(50, "remove_silence", "Rendering non-silent segments…")

    _run_ff([
        "ffmpeg", "-y", "-i", input_path,
        "-filter_complex", filter_complex,
        *map_args,
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "192k",
        output_path,
    ])

    if callback:
        callback(100, "remove_silence", "Silence removed")
    return output_path


# ---------------------------------------------------------------------------
# 3. Detect highlights
# ---------------------------------------------------------------------------

def detect_highlights(
    input_path: str,
    output_dir: str,
    count: int = 5,
    duration: int = 60,
    callback=None,
) -> list[str]:
    os.makedirs(output_dir, exist_ok=True)
    if callback:
        callback(5, "detect_highlights", "Analysing audio energy…")

    media = get_media_info(input_path)
    total_dur = media["duration"]
    if total_dur <= 0:
        return []

    # Dump RMS levels via astats
    rms_file = _tmp_path(output_dir, ".txt")
    _run_ff([
        "ffmpeg", "-y", "-i", input_path,
        "-af", f"astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file={rms_file}",
        "-f", "null", "-",
    ], check=False)

    # Parse RMS values
    rms_data: list[tuple[float, float]] = []
    try:
        with open(rms_file, "r", encoding="utf-8", errors="replace") as fh:
            cur_time = 0.0
            for line in fh:
                line = line.strip()
                m_pts = re.match(r"frame:\d+\s+pts:\d+\s+pts_time:([\d.]+)", line)
                if m_pts:
                    cur_time = float(m_pts.group(1))
                m_val = re.match(r"lavfi\.astats\.Overall\.RMS_level=(-?[\d.]+|inf|-inf)", line)
                if m_val:
                    try:
                        val = float(m_val.group(1))
                    except ValueError:
                        val = -100.0
                    rms_data.append((cur_time, val))
    except FileNotFoundError:
        pass
    finally:
        if os.path.exists(rms_file):
            os.remove(rms_file)

    if not rms_data:
        # Fallback: evenly spaced segments
        step = total_dur / (count + 1)
        peaks = [step * (i + 1) for i in range(count)]
    else:
        # Smooth with a window and pick top peaks
        window = max(1, int(len(rms_data) / (total_dur / 2))) if total_dur > 0 else 1
        smoothed: list[tuple[float, float]] = []
        for i in range(len(rms_data)):
            chunk = [v for _, v in rms_data[max(0, i - window):i + window + 1] if v > -100]
            avg = sum(chunk) / len(chunk) if chunk else -100.0
            smoothed.append((rms_data[i][0], avg))

        smoothed.sort(key=lambda x: x[1], reverse=True)

        peaks: list[float] = []
        half_dur = duration / 2
        for t, _ in smoothed:
            if len(peaks) >= count:
                break
            # Ensure peaks don't overlap
            if all(abs(t - p) > duration for p in peaks):
                peaks.append(t)

    if callback:
        callback(40, "detect_highlights", f"Extracting {len(peaks)} highlight segments…")

    outputs: list[str] = []
    for i, peak in enumerate(sorted(peaks)):
        start = max(0, peak - duration / 2)
        if start + duration > total_dur:
            start = max(0, total_dur - duration)
        seg_dur = min(duration, total_dur - start)

        out_file = os.path.join(output_dir, f"highlight_{i + 1}.mp4")
        _run_ff([
            "ffmpeg", "-y", "-i", input_path,
            "-ss", str(start), "-t", str(seg_dur),
            "-c", "copy",
            out_file,
        ])
        outputs.append(out_file)
        if callback:
            pct = 40 + int(60 * (i + 1) / len(peaks))
            callback(pct, "detect_highlights", f"Highlight {i + 1}/{len(peaks)}")

    if callback:
        callback(100, "detect_highlights", "Highlights extracted")
    return outputs


# ---------------------------------------------------------------------------
# 4. Create shorts (9:16)
# ---------------------------------------------------------------------------

def create_shorts(
    input_path: str,
    output_dir: str,
    count: int = 3,
    duration: int = 60,
    callback=None,
) -> list[str]:
    os.makedirs(output_dir, exist_ok=True)
    if callback:
        callback(5, "create_shorts", "Detecting best moments for shorts…")

    media = get_media_info(input_path)
    total_dur = media["duration"]

    # Re-use highlight detection to find interesting moments
    # We'll inline a simpler version to avoid extra file I/O
    step = total_dur / (count + 1) if total_dur > 0 else 0
    peaks = [step * (i + 1) for i in range(count)]

    # Try audio-based detection (lightweight)
    try:
        hl = detect_highlights(input_path, output_dir, count=count, duration=duration, callback=None)
        # We only need the timestamps, not the files – extract from filenames
        # Actually just re-derive peaks from the files' positions via ffprobe
        # Simpler: use the highlight files, re-encode to 9:16
        if hl:
            outputs: list[str] = []
            for i, hl_path in enumerate(hl):
                if callback:
                    callback(20 + int(70 * i / len(hl)), "create_shorts", f"Creating short {i + 1}/{len(hl)}")
                out_file = os.path.join(output_dir, f"short_{i + 1}.mp4")
                _run_ff([
                    "ffmpeg", "-y", "-i", hl_path,
                    "-vf", "crop=ih*9/16:ih:(iw-ih*9/16)/2:0,scale=1080:1920",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "23",
                    "-c:a", "aac", "-b:a", "192k",
                    "-t", str(duration),
                    out_file,
                ])
                outputs.append(out_file)
                # Clean up highlight file
                if os.path.exists(hl_path):
                    os.remove(hl_path)
            if callback:
                callback(100, "create_shorts", "Shorts created")
            return outputs
    except Exception:
        pass

    # Fallback: evenly spaced
    outputs = []
    for i, peak in enumerate(peaks):
        start = max(0, peak - duration / 2)
        if start + duration > total_dur:
            start = max(0, total_dur - duration)
        seg_dur = min(duration, total_dur - start)
        out_file = os.path.join(output_dir, f"short_{i + 1}.mp4")
        _run_ff([
            "ffmpeg", "-y", "-i", input_path,
            "-ss", str(start), "-t", str(seg_dur),
            "-vf", "crop=ih*9/16:ih:(iw-ih*9/16)/2:0,scale=1080:1920",
            "-c:v", "libx264", "-preset", "fast", "-crf", "23",
            "-c:a", "aac", "-b:a", "192k",
            out_file,
        ])
        outputs.append(out_file)
        if callback:
            pct = 20 + int(80 * (i + 1) / count)
            callback(pct, "create_shorts", f"Short {i + 1}/{count}")

    if callback:
        callback(100, "create_shorts", "Shorts created")
    return outputs


# ---------------------------------------------------------------------------
# 5. Add subtitles (faster-whisper → SRT → burn-in)
# ---------------------------------------------------------------------------

def _seconds_to_srt_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds - int(seconds)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def add_subtitles(
    input_path: str,
    output_path: str,
    font_size: int = 24,
    color: str = "white",
    bg: bool = True,
    callback=None,
) -> str:
    if not _WHISPER_AVAILABLE:
        if callback:
            callback(100, "add_subtitles", "faster-whisper not installed – skipping")
        shutil.copy2(input_path, output_path)
        return output_path

    if callback:
        callback(5, "add_subtitles", "Loading Whisper model…")

    model = WhisperModel("base", device="cpu", compute_type="int8")

    if callback:
        callback(15, "add_subtitles", "Transcribing audio…")

    segments_gen, _info = model.transcribe(input_path, beam_size=5)
    segments_list = list(segments_gen)

    if callback:
        callback(60, "add_subtitles", f"Generating SRT ({len(segments_list)} segments)…")

    # Write SRT
    srt_dir = os.path.dirname(output_path)
    srt_path = os.path.join(srt_dir, f"{uuid.uuid4().hex}.srt")
    with open(srt_path, "w", encoding="utf-8") as fh:
        for i, seg in enumerate(segments_list, 1):
            fh.write(f"{i}\n")
            fh.write(f"{_seconds_to_srt_time(seg.start)} --> {_seconds_to_srt_time(seg.end)}\n")
            fh.write(f"{seg.text.strip()}\n\n")

    if callback:
        callback(70, "add_subtitles", "Burning subtitles into video…")

    # Colour mapping
    color_map = {
        "white": "&H00FFFFFF",
        "yellow": "&H0000FFFF",
        "red": "&H000000FF",
        "green": "&H0000FF00",
        "blue": "&H00FF0000",
        "cyan": "&H00FFFF00",
    }
    primary_colour = color_map.get(color.lower(), "&H00FFFFFF")
    bg_style = ",BorderStyle=3" if bg else ""

    # Escape backslashes for Windows paths in the subtitles filter
    srt_escaped = srt_path.replace("\\", "/").replace(":", "\\\\:")

    _run_ff([
        "ffmpeg", "-y", "-i", input_path,
        "-vf",
        f"subtitles={srt_escaped}:force_style='FontSize={font_size},"
        f"PrimaryColour={primary_colour},OutlineColour=&H00000000,"
        f"Outline=2,Shadow=1,MarginV=30,Alignment=2{bg_style}'",
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "192k",
        output_path,
    ])

    # Clean up SRT
    if os.path.exists(srt_path):
        os.remove(srt_path)

    if callback:
        callback(100, "add_subtitles", "Subtitles added")
    return output_path


# ---------------------------------------------------------------------------
# 6. Zoom effect (Ken Burns)
# ---------------------------------------------------------------------------

def apply_zoom_effect(
    input_path: str,
    output_path: str,
    intensity: float = 1.2,
    callback=None,
) -> str:
    if callback:
        callback(10, "apply_zoom", "Preparing zoom effect…")

    media = get_media_info(input_path)
    w, h = media["width"], media["height"]
    fps = media["fps"]

    if w == 0 or h == 0:
        shutil.copy2(input_path, output_path)
        if callback:
            callback(100, "apply_zoom", "Skipped – no video stream")
        return output_path

    zoom_speed = 0.0005
    zp_filter = (
        f"zoompan=z='min(zoom+{zoom_speed},{intensity})':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s={w}x{h}:fps={fps}"
    )

    if callback:
        callback(30, "apply_zoom", "Applying zoom…")

    _run_ff([
        "ffmpeg", "-y", "-i", input_path,
        "-vf", zp_filter,
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "192k",
        output_path,
    ])

    if callback:
        callback(100, "apply_zoom", "Zoom applied")
    return output_path


# ---------------------------------------------------------------------------
# 7. Transitions (fade in/out)
# ---------------------------------------------------------------------------

def apply_transitions(
    input_path: str,
    output_path: str,
    transition_duration: float = 0.5,
    callback=None,
) -> str:
    if callback:
        callback(10, "apply_transitions", "Calculating fade points…")

    media = get_media_info(input_path)
    total_dur = media["duration"]

    if total_dur <= 0:
        shutil.copy2(input_path, output_path)
        if callback:
            callback(100, "apply_transitions", "Skipped – unknown duration")
        return output_path

    fade_out_start = max(0, total_dur - transition_duration)

    vf = (
        f"fade=t=in:st=0:d={transition_duration},"
        f"fade=t=out:st={fade_out_start}:d={transition_duration}"
    )
    af = (
        f"afade=t=in:st=0:d={transition_duration},"
        f"afade=t=out:st={fade_out_start}:d={transition_duration}"
    )

    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-vf", vf,
    ]
    if media["has_audio"]:
        cmd += ["-af", af]
    cmd += [
        "-c:v", "libx264", "-preset", "fast", "-crf", "23",
        "-c:a", "aac", "-b:a", "192k",
        output_path,
    ]

    if callback:
        callback(40, "apply_transitions", "Rendering fades…")

    _run_ff(cmd)

    if callback:
        callback(100, "apply_transitions", "Transitions applied")
    return output_path


# ---------------------------------------------------------------------------
# 8. Background music
# ---------------------------------------------------------------------------

def add_background_music(
    input_path: str,
    music_path: str,
    output_path: str,
    volume: float = 0.3,
    callback=None,
) -> str:
    if not os.path.isfile(music_path):
        if callback:
            callback(100, "background_music", "Music file not found – skipping")
        shutil.copy2(input_path, output_path)
        return output_path

    if callback:
        callback(20, "background_music", "Mixing background music…")

    _run_ff([
        "ffmpeg", "-y", "-i", input_path, "-i", music_path,
        "-filter_complex",
        f"[1:a]volume={volume},aloop=loop=-1:size=2e+09[music];"
        f"[0:a][music]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        output_path,
    ])

    if callback:
        callback(100, "background_music", "Background music added")
    return output_path


# ---------------------------------------------------------------------------
# 9. Export / transcode
# ---------------------------------------------------------------------------

def export_final(
    input_path: str,
    output_path: str,
    resolution: str = "1920x1080",
    fmt: str = "mp4",
    fps: int = 30,
    callback=None,
) -> str:
    if callback:
        callback(10, "export", "Encoding final output…")

    _run_ff([
        "ffmpeg", "-y", "-i", input_path,
        "-c:v", "libx264", "-preset", "medium", "-crf", "23",
        "-c:a", "aac", "-b:a", "192k",
        "-r", str(fps),
        "-s", resolution,
        "-movflags", "+faststart",
        output_path,
    ])

    if callback:
        callback(100, "export", "Export complete")
    return output_path


# ---------------------------------------------------------------------------
# 10. Orchestrator
# ---------------------------------------------------------------------------

def process_video(
    input_path: str,
    output_dir: str,
    temp_dir: str,
    options: dict,
    progress_callback=None,
) -> list[str]:
    """Chain enabled processing steps and return list of output file paths."""
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(temp_dir, exist_ok=True)

    # Determine enabled steps (order matters)
    steps: list[str] = []
    if options.get("remove_silence"):
        steps.append("remove_silence")
    if options.get("detect_highlights"):
        steps.append("detect_highlights")
    if options.get("create_shorts"):
        steps.append("create_shorts")
    if options.get("add_subtitles"):
        steps.append("add_subtitles")
    if options.get("apply_zoom"):
        steps.append("apply_zoom")
    if options.get("apply_transitions"):
        steps.append("apply_transitions")
    if options.get("background_music_id"):
        steps.append("background_music")
    # Always export at the end
    steps.append("export")

    total_steps = len(steps)
    current_file = input_path
    output_files: list[str] = []

    def make_step_cb(step_idx: int, step_name: str):
        """Return a callback that maps per-step 0-100 to overall progress."""
        def cb(pct, stage, detail):
            base = int(100 * step_idx / total_steps)
            span = int(100 / total_steps)
            overall = base + int(span * pct / 100)
            if progress_callback:
                progress_callback(min(overall, 99), stage, detail)
        return cb

    for idx, step in enumerate(steps):
        cb = make_step_cb(idx, step)
        ext = f".{options.get('output_format', 'mp4')}"

        try:
            if step == "remove_silence":
                out = _tmp_path(temp_dir, ext)
                remove_silence(
                    current_file, out,
                    threshold_db=options.get("silence_threshold_db", -35),
                    min_duration=options.get("min_silence_duration", 0.5),
                    callback=cb,
                )
                current_file = out

            elif step == "detect_highlights":
                hl_dir = os.path.join(output_dir, "highlights")
                os.makedirs(hl_dir, exist_ok=True)
                hl_files = detect_highlights(
                    current_file, hl_dir,
                    count=options.get("highlight_count", 5),
                    duration=options.get("highlight_duration", 60),
                    callback=cb,
                )
                output_files.extend(hl_files)
                # highlights are separate outputs; main pipeline continues unchanged

            elif step == "create_shorts":
                sh_dir = os.path.join(output_dir, "shorts")
                os.makedirs(sh_dir, exist_ok=True)
                sh_files = create_shorts(
                    current_file, sh_dir,
                    count=options.get("shorts_count", 3),
                    duration=options.get("shorts_duration", 60),
                    callback=cb,
                )
                output_files.extend(sh_files)

            elif step == "add_subtitles":
                out = _tmp_path(temp_dir, ext)
                add_subtitles(
                    current_file, out,
                    font_size=options.get("subtitle_font_size", 24),
                    color=options.get("subtitle_color", "white"),
                    bg=options.get("subtitle_bg", True),
                    callback=cb,
                )
                current_file = out

            elif step == "apply_zoom":
                out = _tmp_path(temp_dir, ext)
                apply_zoom_effect(
                    current_file, out,
                    intensity=options.get("zoom_intensity", 1.2),
                    callback=cb,
                )
                current_file = out

            elif step == "apply_transitions":
                out = _tmp_path(temp_dir, ext)
                apply_transitions(
                    current_file, out,
                    transition_duration=options.get("transition_duration", 0.5),
                    callback=cb,
                )
                current_file = out

            elif step == "background_music":
                music_path = options.get("background_music_path", "")
                if music_path and os.path.isfile(music_path):
                    out = _tmp_path(temp_dir, ext)
                    add_background_music(
                        current_file, music_path, out,
                        volume=options.get("music_volume", 0.3),
                        callback=cb,
                    )
                    current_file = out

            elif step == "export":
                base_name = os.path.splitext(os.path.basename(input_path))[0]
                final_name = f"{base_name}_edited{ext}"
                final_path = os.path.join(output_dir, final_name)
                export_final(
                    current_file, final_path,
                    resolution=options.get("output_resolution", "1920x1080"),
                    fmt=options.get("output_format", "mp4"),
                    fps=options.get("output_fps", 30),
                    callback=cb,
                )
                output_files.insert(0, final_path)  # main output first

        except Exception as exc:
            raise RuntimeError(f"Step '{step}' failed: {exc}") from exc

    # Clean up temp files
    for f in os.listdir(temp_dir):
        fp = os.path.join(temp_dir, f)
        try:
            if os.path.isfile(fp):
                os.remove(fp)
        except OSError:
            pass

    if progress_callback:
        progress_callback(100, "done", "Processing complete")

    return output_files
