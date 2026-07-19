"""Assemble rendered shot MP4 files into one release-oriented sequence."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from storage.file_store import ensure_dir, read_json, utc_now, write_json


TRANSITIONS = {"none", "fade", "fadeblack"}
DEFAULT_TRANSITION_DURATION = 0.24


def assemble_video_sequence(
    project_dir: str | Path,
    *,
    shot_ids: list[str] | None = None,
    transition: str = "fadeblack",
    transition_duration: float = DEFAULT_TRANSITION_DURATION,
    ffmpeg_binary: str | None = None,
    ffprobe_binary: str | None = None,
    run_command: Callable[..., Any] = subprocess.run,
    probe_duration: Callable[[Path], float] | None = None,
) -> dict[str, Any]:
    project = Path(project_dir)
    video_dir = project / "video_mvp"
    output = video_dir / "final" / "final_video.mp4"
    manifest_path = video_dir / "final_video_manifest.json"
    manifest: dict[str, Any] = {
        "project_id": project.name,
        "output_video": _project_relative(project, output),
        "transition": {"type": transition, "duration_sec": transition_duration},
        "shots": [],
        "status": "failed",
        "error": None,
        "created_at": utc_now(),
    }

    if transition not in TRANSITIONS:
        return _failed(manifest_path, manifest, f"Unsupported transition: {transition}.")
    if not 0 <= transition_duration <= 2:
        return _failed(manifest_path, manifest, "Transition duration must be between 0 and 2 seconds.")

    shot_table_path = video_dir / "shot_table.json"
    if not shot_table_path.is_file():
        return _failed(manifest_path, manifest, f"Shot table not found: {shot_table_path}")
    shot_table = read_json(shot_table_path)
    ordered_ids = _ordered_shot_ids(shot_table)
    selected_ids = shot_ids or ordered_ids
    if not selected_ids:
        return _failed(manifest_path, manifest, "No shot IDs were selected for assembly.")
    unknown = [shot_id for shot_id in selected_ids if shot_id not in ordered_ids]
    if unknown:
        return _failed(manifest_path, manifest, f"Unknown shot IDs: {', '.join(unknown)}")

    inputs = [video_dir / "rendered_shots" / f"{shot_id}.mp4" for shot_id in selected_ids]
    missing = [path.name for path in inputs if not path.is_file()]
    if missing:
        return _failed(manifest_path, manifest, f"Rendered shot files are missing: {', '.join(missing)}")

    ffmpeg = _resolve_ffmpeg(ffmpeg_binary)
    ffprobe = _resolve_ffprobe(ffprobe_binary, ffmpeg)
    if not ffmpeg:
        return _failed(manifest_path, manifest, "FFmpeg was not found.")
    if not probe_duration and not ffprobe:
        return _failed(manifest_path, manifest, "FFprobe was not found.")

    duration_reader = probe_duration or (lambda path: _probe_duration(path, ffprobe or "ffprobe", run_command))
    try:
        durations = [float(duration_reader(path)) for path in inputs]
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        return _failed(manifest_path, manifest, f"Unable to probe shot duration: {type(exc).__name__}: {exc}")
    if any(duration <= 0 for duration in durations):
        return _failed(manifest_path, manifest, "Every rendered shot must have a positive duration.")
    if transition != "none" and len(inputs) > 1 and any(duration <= transition_duration for duration in durations):
        return _failed(manifest_path, manifest, "Transition duration must be shorter than every shot.")

    for shot_id, path, duration in zip(selected_ids, inputs, durations):
        manifest["shots"].append(
            {"shot_id": shot_id, "path": _project_relative(project, path), "duration_sec": round(duration, 3)}
        )
    expected_duration = sum(durations)
    if transition != "none":
        expected_duration -= transition_duration * max(0, len(inputs) - 1)
    manifest["expected_duration_sec"] = round(expected_duration, 3)

    ensure_dir(output.parent)
    command = [ffmpeg, "-y"]
    for path in inputs:
        command.extend(["-i", str(path)])
    filter_graph, video_label, audio_label = _filter_graph(durations, transition, transition_duration)
    command.extend(
        [
            "-filter_complex",
            filter_graph,
            "-map",
            video_label,
            "-map",
            audio_label,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    try:
        result = run_command(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        return _failed(manifest_path, manifest, f"Unable to run FFmpeg: {type(exc).__name__}: {exc}")
    if getattr(result, "returncode", 1) != 0:
        details = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "Unknown FFmpeg error").strip()
        return _failed(manifest_path, manifest, f"FFmpeg sequence assembly failed: {details}")
    if not output.is_file():
        return _failed(manifest_path, manifest, "FFmpeg completed without creating the final MP4.")

    manifest.update({"status": "assembled", "error": None, "created_at": utc_now()})
    write_json(manifest_path, manifest)
    return manifest


def _ordered_shot_ids(shot_table: Any) -> list[str]:
    shots = shot_table.get("shots") if isinstance(shot_table, dict) else None
    if not isinstance(shots, list):
        raise ValueError("shot_table.json must contain a shots array.")
    return [str(shot.get("shot_id")) for shot in shots if isinstance(shot, dict) and shot.get("shot_id")]


def _filter_graph(durations: list[float], transition: str, transition_duration: float) -> tuple[str, str, str]:
    count = len(durations)
    if count == 1:
        return "[0:v]settb=AVTB[vout];[0:a]aresample=async=1:first_pts=0[aout]", "[vout]", "[aout]"
    if transition == "none":
        inputs = "".join(f"[{index}:v][{index}:a]" for index in range(count))
        return f"{inputs}concat=n={count}:v=1:a=1[vout][aout]", "[vout]", "[aout]"

    filters: list[str] = []
    for index in range(count):
        filters.append(f"[{index}:v]settb=AVTB[v{index}]")
        filters.append(f"[{index}:a]aresample=async=1:first_pts=0[a{index}]")
    current_video = "v0"
    current_audio = "a0"
    cumulative = durations[0]
    for index in range(1, count):
        output_video = "vout" if index == count - 1 else f"vx{index}"
        output_audio = "aout" if index == count - 1 else f"ax{index}"
        offset = round(cumulative - transition_duration, 3)
        filters.append(
            f"[{current_video}][v{index}]xfade=transition={transition}:duration={transition_duration}:offset={offset}[{output_video}]"
        )
        filters.append(f"[{current_audio}][a{index}]acrossfade=d={transition_duration}:c1=tri:c2=tri[{output_audio}]")
        current_video = output_video
        current_audio = output_audio
        cumulative += durations[index] - transition_duration
    return ";".join(filters), "[vout]", "[aout]"


def _probe_duration(path: Path, ffprobe: str, run_command: Callable[..., Any]) -> float:
    command = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    result = run_command(command, capture_output=True, text=True, check=False)
    if getattr(result, "returncode", 1) != 0:
        details = (getattr(result, "stderr", "") or "Unknown FFprobe error").strip()
        raise RuntimeError(details)
    return float(str(getattr(result, "stdout", "")).strip())


def _resolve_ffmpeg(explicit: str | None) -> str | None:
    return explicit or os.environ.get("FFMPEG_BINARY", "").strip() or shutil.which("ffmpeg")


def _resolve_ffprobe(explicit: str | None, ffmpeg: str | None) -> str | None:
    configured = explicit or os.environ.get("FFPROBE_BINARY", "").strip()
    if configured:
        return configured
    if ffmpeg:
        sibling = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe")


def _failed(path: Path, manifest: dict[str, Any], error: str) -> dict[str, Any]:
    manifest.update({"status": "failed", "error": error, "created_at": utc_now()})
    write_json(path, manifest)
    return manifest


def _project_relative(project_dir: Path, path: Path) -> str:
    return path.relative_to(project_dir).as_posix()
