"""Render one static preview image into a short vertical H.264 MP4."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from config import PROJECT_ID
from storage.file_store import ensure_dir, utc_now, write_json


DURATION_SEC = 5
FPS = 25
WIDTH = 1080
HEIGHT = 1920
MOTION_TYPES = {"none", "slow_zoom_in"}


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
    manifest = _base_manifest(project, shot_id, preview, output, motion)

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
        str(DURATION_SEC),
        "-r",
        str(FPS),
        "-vf",
        _video_filter(motion),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]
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
    write_json(video_dir / "shot_render_manifest.json", manifest)
    return manifest


def _base_manifest(project_dir: Path, shot_id: str, preview: Path, output: Path, motion: str) -> dict[str, Any]:
    return {
        "project_id": project_dir.name or PROJECT_ID,
        "shot_id": shot_id,
        "input_preview": _project_relative(project_dir, preview),
        "output_video": _project_relative(project_dir, output),
        "duration_sec": DURATION_SEC,
        "fps": FPS,
        "width": WIDTH,
        "height": HEIGHT,
        "backend": "ffmpeg",
        "motion": {"type": motion, "duration_sec": DURATION_SEC, "fps": FPS},
        "status": "failed",
        "error": None,
        "created_at": utc_now(),
    }


def _failed(video_dir: Path, manifest: dict[str, Any], error: str) -> dict[str, Any]:
    manifest.update({"status": "failed", "error": error, "created_at": utc_now()})
    write_json(video_dir / "shot_render_manifest.json", manifest)
    return manifest


def _project_relative(project_dir: Path, path: Path) -> str:
    return path.relative_to(project_dir).as_posix()


def _resolve_ffmpeg_binary(explicit_binary: str | None) -> str | None:
    if explicit_binary:
        return str(explicit_binary)
    configured = os.environ.get("FFMPEG_BINARY", "").strip()
    return configured or shutil.which("ffmpeg")


def _video_filter(motion: str) -> str:
    base = f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2"
    if motion == "slow_zoom_in":
        frames = DURATION_SEC * FPS
        return (
            f"{base},zoompan="
            f"z='min(zoom+0.00032,1.04)':"
            f"x='iw/2-(iw/zoom/2)':"
            f"y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},format=yuv420p"
        )
    return f"{base},format=yuv420p"
