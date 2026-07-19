"""Render one static preview image into a short vertical H.264 MP4."""

from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any, Callable

from config import PROJECT_ID
from storage.file_store import ensure_dir, read_json, utc_now, write_json


DEFAULT_DURATION_SEC = 5
FPS = 25
WIDTH = 1080
HEIGHT = 1920
MOTION_TYPES = {"none", "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right"}


def render_shot(
    project_dir: str | Path,
    shot_id: str,
    *,
    ffmpeg_binary: str | None = None,
    motion: str = "none",
    run_command: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Render ``shot_id`` and always persist a render manifest on failure."""
    project = Path(project_dir)
    video_dir = project / "video_mvp"
    preview = video_dir / "shot_previews" / f"{shot_id}_preview.png"
    output = video_dir / "rendered_shots" / f"{shot_id}.mp4"
    mixed_audio = video_dir / "mixed_audio" / f"{shot_id}.wav"
    generated_audio = video_dir / "generated_audio" / f"{shot_id}.wav"
    audio = mixed_audio if mixed_audio.is_file() else generated_audio
    audio_duration = _wav_duration(audio) if audio.is_file() else None
    planned_duration = _planned_duration(video_dir, shot_id)
    audio_tail = 0.0 if mixed_audio.is_file() else 0.2
    duration_sec = max(planned_duration, round((audio_duration or 0) + audio_tail, 3))
    manifest = _base_manifest(project, shot_id, preview, output, motion, audio if audio.is_file() else None, duration_sec, audio_duration)

    if motion not in MOTION_TYPES:
        return _failed(video_dir, manifest, f"Unsupported motion type: {motion}. Use one of: {', '.join(sorted(MOTION_TYPES))}.")

    if not preview.is_file():
        return _failed(video_dir, manifest, f"Preview image not found: {preview}")
    binary = _resolve_ffmpeg_binary(ffmpeg_binary)
    if not binary:
        return _failed(
            video_dir,
            manifest,
            "FFmpeg was not found. Install FFmpeg, set FFMPEG_BINARY, or add ffmpeg to PATH before running --render-shot.",
        )

    ensure_dir(output.parent)
    command = [
        binary,
        "-y",
        "-loop",
        "1",
        "-framerate",
        str(FPS),
        "-i",
        str(preview),
        "-t",
        f"{duration_sec:g}",
        "-r",
        str(FPS),
        "-vf",
        _video_filter(motion, duration_sec),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
    ]
    if audio.is_file():
        command[8:8] = ["-i", str(audio)]
    else:
        command[8:8] = [
            "-f",
            "lavfi",
            "-t",
            f"{duration_sec:g}",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=48000",
        ]
    command.extend(["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"])
    if audio.is_file():
        command.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"])
    command.append(str(output))
    try:
        result = run_command(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        return _failed(video_dir, manifest, f"Unable to run FFmpeg: {type(exc).__name__}: {exc}")
    if getattr(result, "returncode", 1) != 0:
        details = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "Unknown FFmpeg error").strip()
        return _failed(video_dir, manifest, f"FFmpeg render failed: {details}")
    if not output.is_file():
        return _failed(video_dir, manifest, "FFmpeg completed without creating the expected MP4 output.")

    manifest.update({"status": "rendered", "error": None, "created_at": utc_now()})
    _write_manifest(video_dir, manifest)
    return manifest


def _base_manifest(
    project_dir: Path,
    shot_id: str,
    preview: Path,
    output: Path,
    motion: str,
    audio: Path | None,
    duration_sec: float,
    audio_duration: float | None,
) -> dict[str, Any]:
    return {
        "project_id": project_dir.name or PROJECT_ID,
        "shot_id": shot_id,
        "input_preview": _project_relative(project_dir, preview),
        "output_video": _project_relative(project_dir, output),
        "duration_sec": duration_sec,
        "fps": FPS,
        "width": WIDTH,
        "height": HEIGHT,
        "backend": "ffmpeg",
        "motion": {"type": motion, "duration_sec": duration_sec, "fps": FPS},
        "audio": {
            "status": "included" if audio else "synthetic_silence",
            "source": _project_relative(project_dir, audio) if audio else None,
            "duration_sec": audio_duration,
        },
        "status": "failed",
        "error": None,
        "created_at": utc_now(),
    }


def _failed(video_dir: Path, manifest: dict[str, Any], error: str) -> dict[str, Any]:
    manifest.update({"status": "failed", "error": error, "created_at": utc_now()})
    _write_manifest(video_dir, manifest)
    return manifest


def _write_manifest(video_dir: Path, manifest: dict[str, Any]) -> None:
    shot_id = str(manifest.get("shot_id") or "unknown")
    write_json(video_dir / "rendered_shots" / f"{shot_id}_manifest.json", manifest)
    write_json(video_dir / "shot_render_manifest.json", manifest)


def _project_relative(project_dir: Path, path: Path) -> str:
    return path.relative_to(project_dir).as_posix()


def _resolve_ffmpeg_binary(explicit_binary: str | None) -> str | None:
    if explicit_binary:
        return str(explicit_binary)
    configured = os.environ.get("FFMPEG_BINARY", "").strip()
    return configured or shutil.which("ffmpeg")


def _video_filter(motion: str, duration_sec: float = DEFAULT_DURATION_SEC) -> str:
    base = f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2"
    frames = max(2, round(duration_sec * FPS))
    if motion == "slow_zoom_in":
        return (
            f"{base},zoompan="
            f"z='min(zoom+0.00032,1.04)':"
            f"x='iw/2-(iw/zoom/2)':"
            f"y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p"
        )
    if motion == "slow_zoom_out":
        return (
            f"{base},zoompan="
            f"z='if(eq(on,0),1.04,max(zoom-0.00032,1.0))':"
            f"x='iw/2-(iw/zoom/2)':"
            f"y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p"
        )
    if motion in {"pan_left", "pan_right"}:
        progress = f"min(on/{frames - 1},1)"
        x = f"(iw-iw/zoom)*(1-{progress})" if motion == "pan_left" else f"(iw-iw/zoom)*{progress}"
        return (
            f"{base},zoompan="
            f"z='1.04':"
            f"x='{x}':"
            f"y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p"
        )
    return f"{base},format=yuv420p"


def _wav_duration(path: Path) -> float | None:
    try:
        with wave.open(str(path), "rb") as handle:
            frame_rate = handle.getframerate()
            return handle.getnframes() / frame_rate if frame_rate else None
    except (OSError, EOFError, wave.Error):
        return None


def _planned_duration(video_dir: Path, shot_id: str) -> float:
    try:
        shot_table = read_json(video_dir / "shot_table.json")
        shots = shot_table.get("shots") if isinstance(shot_table, dict) else None
        if isinstance(shots, list):
            for shot in shots:
                if isinstance(shot, dict) and shot.get("shot_id") == shot_id:
                    value = float(shot.get("render_duration_sec") or DEFAULT_DURATION_SEC)
                    return max(0.5, min(30.0, value))
    except (OSError, TypeError, ValueError):
        pass
    return float(DEFAULT_DURATION_SEC)
