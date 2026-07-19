"""Create shot-scoped dialogue, ambience, and lightweight procedural foley mixes."""

from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any, Callable

from storage.file_store import ensure_dir, read_json, utc_now, write_json


CUE_SPECS: dict[str, tuple[str, str, float]] = {
    "system_pulse": ("sine=frequency=720:sample_rate=48000:duration=0.22", "volume=0.07,afade=t=out:st=0.08:d=0.14", 0.08),
    "tension_hit": ("sine=frequency=88:sample_rate=48000:duration=0.34", "volume=0.12,afade=t=out:st=0.05:d=0.29", 0.18),
    "cloth_shift": ("anoisesrc=color=pink:sample_rate=48000:duration=0.2", "highpass=f=550,lowpass=f=2600,volume=0.045,afade=t=out:st=0.08:d=0.12", 0.45),
    "metal_pickup": ("sine=frequency=1750:sample_rate=48000:duration=0.13", "tremolo=f=28:d=0.75,volume=0.065,afade=t=out:st=0.04:d=0.09", 0.42),
    "rope_pull": ("anoisesrc=color=pink:sample_rate=48000:duration=0.34", "highpass=f=100,lowpass=f=850,volume=0.075,afade=t=out:st=0.12:d=0.22", 0.42),
    "body_whoosh": ("anoisesrc=color=white:sample_rate=48000:duration=0.25", "highpass=f=800,lowpass=f=5200,volume=0.045,afade=t=in:d=0.05,afade=t=out:st=0.1:d=0.15", 0.42),
    "punch_whoosh": ("anoisesrc=color=white:sample_rate=48000:duration=0.28", "highpass=f=320,lowpass=f=3600,volume=0.07,afade=t=in:d=0.05,afade=t=out:st=0.12:d=0.16", 0.45),
    "cord_snap": ("anoisesrc=color=white:sample_rate=48000:duration=0.11", "highpass=f=1800,lowpass=f=7200,volume=0.075,afade=t=out:st=0.03:d=0.08", 0.5),
    "bundle_thud": ("sine=frequency=78:sample_rate=48000:duration=0.3", "volume=0.15,afade=t=out:st=0.04:d=0.26", 0.52),
    "paper_grab": ("anoisesrc=color=pink:sample_rate=48000:duration=0.24", "highpass=f=1200,lowpass=f=5200,volume=0.04,afade=t=out:st=0.08:d=0.16", 0.52),
    "running_steps": ("anoisesrc=color=brown:sample_rate=48000:duration=0.7", "highpass=f=70,lowpass=f=460,tremolo=f=5:d=0.75,volume=0.08,afade=t=out:st=0.45:d=0.25", 0.35),
    "metal_handoff": ("sine=frequency=1320:sample_rate=48000:duration=0.12", "tremolo=f=22:d=0.7,volume=0.05,afade=t=out:st=0.04:d=0.08", 0.48),
    "crowd_drop": ("anoisesrc=color=pink:sample_rate=48000:duration=0.45", "highpass=f=160,lowpass=f=1200,volume=0.035,afade=t=out:st=0.15:d=0.3", 0.12),
    "anomaly_rise": ("sine=frequency=220:sample_rate=48000:duration=1.2", "aecho=0.8:0.7:90:0.35,volume=0.045,afade=t=in:d=0.25,afade=t=out:st=0.75:d=0.45", 0.18),
    "movement_rustle": ("anoisesrc=color=pink:sample_rate=48000:duration=0.22", "highpass=f=400,lowpass=f=2400,volume=0.035,afade=t=out:st=0.08:d=0.14", 0.45),
}


def design_shot_sound(
    project_dir: str | Path,
    shot_id: str,
    *,
    ffmpeg_binary: str | None = None,
    run_command: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    project = Path(project_dir)
    video_dir = project / "video_mvp"
    output = video_dir / "mixed_audio" / f"{shot_id}.wav"
    manifest_path = video_dir / "sound_design_manifests" / f"{shot_id}.json"
    table = read_json(video_dir / "shot_table.json")
    shot = next((item for item in table.get("shots", []) if isinstance(item, dict) and item.get("shot_id") == shot_id), None)
    if shot is None:
        raise ValueError(f"Shot ID not found: {shot_id}")
    planned_duration = max(0.5, float(shot.get("render_duration_sec") or shot.get("duration_sec") or 3))
    cues = [str(item) for item in shot.get("sound_cues", []) if str(item) in CUE_SPECS]
    voice = video_dir / "generated_audio" / f"{shot_id}.wav"
    voice_duration = _wav_duration(voice) if voice.is_file() else 0.0
    duration = max(planned_duration, voice_duration + 0.2 if voice_duration else planned_duration)
    ffmpeg = ffmpeg_binary or os.environ.get("FFMPEG_BINARY", "").strip() or shutil.which("ffmpeg")
    manifest = {
        "project_id": project.name,
        "shot_id": shot_id,
        "duration_sec": duration,
        "voice_source": voice.relative_to(project).as_posix() if voice.is_file() else None,
        "ambience": str(shot.get("ambience") or "weathered_harbor"),
        "sound_cues": cues,
        "output_audio": output.relative_to(project).as_posix(),
        "status": "failed",
        "error": None,
        "created_at": utc_now(),
    }
    if not ffmpeg:
        manifest["error"] = "FFmpeg was not found."
        write_json(manifest_path, manifest)
        return manifest
    ensure_dir(output.parent)
    command = [ffmpeg, "-y"]
    if voice.is_file():
        command.extend(["-i", str(voice)])
    else:
        command.extend(["-f", "lavfi", "-t", f"{duration:g}", "-i", "anullsrc=channel_layout=mono:sample_rate=48000"])
    command.extend(["-f", "lavfi", "-t", f"{duration:g}", "-i", "anoisesrc=color=pink:sample_rate=48000"])
    for cue in cues:
        command.extend(["-f", "lavfi", "-i", CUE_SPECS[cue][0]])
    filters = [
        f"[0:a]aresample=48000,apad=whole_dur={duration:g},atrim=0:{duration:g},volume=1.0[voice]",
        f"[1:a]highpass=f=70,lowpass=f=1450,volume={'0.006' if voice.is_file() else '0.011'},atrim=0:{duration:g}[amb]",
    ]
    mix_labels = ["[voice]", "[amb]"]
    for index, cue in enumerate(cues, start=2):
        _, cue_filter, position = CUE_SPECS[cue]
        delay_ms = max(0, round(duration * position * 1000))
        label = f"cue{index}"
        filters.append(f"[{index}:a]{cue_filter},adelay={delay_ms}:all=1[{label}]")
        mix_labels.append(f"[{label}]")
    filters.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:dropout_transition=0,"
        f"atrim=0:{duration:g},alimiter=limit=0.95[out]"
    )
    command.extend(
        [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[out]",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(output),
        ]
    )
    result = run_command(command, capture_output=True, text=True, check=False)
    if getattr(result, "returncode", 1) != 0 or not output.is_file():
        manifest["error"] = (getattr(result, "stderr", "") or "FFmpeg sound design failed.").strip()
        write_json(manifest_path, manifest)
        return manifest
    manifest.update({"status": "mixed", "created_at": utc_now()})
    write_json(manifest_path, manifest)
    return manifest


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            return handle.getnframes() / handle.getframerate() if handle.getframerate() else 0.0
    except (OSError, EOFError, wave.Error):
        return 0.0
