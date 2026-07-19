"""Fail-closed one-command release render for every verified platform shot."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from agents.video.shot_static_composer_agent import ShotStaticComposerAgent
from storage.file_store import read_json, utc_now, write_json
from tools.shot_renderer import render_shot
from tools.shot_sound_designer import design_shot_sound
from tools.video_sequence_assembler import assemble_video_sequence
from tools.voiceover_generator import generate_voiceover


PIPELINE_VERSION = "release-v2-content-audio"


def render_video_release(
    project_dir: str | Path,
    *,
    voice_backend: str = "edge_tts",
    layout: str = "full_frame",
    transition: str = "none",
    ffmpeg_binary: str | None = None,
) -> dict[str, Any]:
    project = Path(project_dir)
    video_dir = project / "video_mvp"
    output_path = video_dir / "release_render_manifest.json"
    table = read_json(video_dir / "shot_table.json")
    readiness = read_json(video_dir / "shot_visual_readiness_review.json")
    if readiness.get("status") != "passed":
        raise RuntimeError("Shot visual readiness must pass before a release render.")

    shots = [item for item in table.get("shots", []) if isinstance(item, dict)]
    if not shots:
        raise RuntimeError("shot_table.json contains no shots.")
    try:
        previous = read_json(output_path) if output_path.is_file() else {}
    except (OSError, ValueError, TypeError):
        previous = {}
    previous_by_id = {
        str(item.get("shot_id")): item
        for item in previous.get("shots", [])
        if isinstance(item, dict) and item.get("shot_id")
    }
    manifest: dict[str, Any] = {
        "project_id": project.name,
        "created_at": utc_now(),
        "pipeline_version": PIPELINE_VERSION,
        "status": "rendering",
        "shot_count": len(shots),
        "voice_backend": voice_backend,
        "layout": layout,
        "transition": transition,
        "shots": [],
        "final_video": None,
        "error": None,
    }
    write_json(output_path, manifest)
    composer = ShotStaticComposerAgent(project)

    try:
        for index, shot in enumerate(shots, start=1):
            shot_id = str(shot.get("shot_id") or "")
            if not shot_id:
                raise RuntimeError(f"Shot {index} has no shot_id.")
            signature = _shot_signature(project, shot)
            previous_entry = previous_by_id.get(shot_id, {})
            if _can_resume_shot(video_dir, shot_id, signature, previous_entry):
                print(f"[{index}/{len(shots)}] resume {shot_id}", flush=True)
                manifest["shots"].append(previous_entry)
                manifest["updated_at"] = utc_now()
                write_json(output_path, manifest)
                continue
            print(f"[{index}/{len(shots)}] compose {shot_id}", flush=True)
            composition = composer.run(shot_id, layout=layout)
            print(f"[{index}/{len(shots)}] voice {shot_id}", flush=True)
            voice = generate_voiceover(
                project,
                shot_id,
                backend=voice_backend,
                ffmpeg_binary=ffmpeg_binary,
            )
            if voice.get("status") not in {"generated", "skipped"}:
                raise RuntimeError(f"Voice generation failed for {shot_id}: {voice.get('error')}")
            print(f"[{index}/{len(shots)}] sound {shot_id}", flush=True)
            sound = design_shot_sound(project, shot_id, ffmpeg_binary=ffmpeg_binary)
            if sound.get("status") != "mixed":
                raise RuntimeError(f"Sound design failed for {shot_id}: {sound.get('error')}")
            print(f"[{index}/{len(shots)}] render {shot_id}", flush=True)
            rendered = render_shot(
                project,
                shot_id,
                ffmpeg_binary=ffmpeg_binary,
                motion=str(shot.get("motion") or "none"),
            )
            if rendered.get("status") != "rendered":
                raise RuntimeError(f"Shot render failed for {shot_id}: {rendered.get('error')}")
            manifest["shots"].append(
                {
                    "shot_id": shot_id,
                    "signature": signature,
                    "composition": composition.get("output_path"),
                    "voice_status": voice.get("status"),
                    "sound_status": sound.get("status"),
                    "render_status": rendered.get("status"),
                    "duration_sec": rendered.get("duration_sec"),
                }
            )
            manifest["updated_at"] = utc_now()
            write_json(output_path, manifest)

        final = assemble_video_sequence(
            project,
            transition=transition,
            transition_duration=0.0 if transition == "none" else 0.24,
            ffmpeg_binary=ffmpeg_binary,
        )
        if final.get("status") != "assembled":
            raise RuntimeError(f"Final assembly failed: {final.get('error')}")
        manifest.update(
            {
                "status": "rendered",
                "updated_at": utc_now(),
                "final_video": final.get("output_video"),
                "final_duration_sec": final.get("expected_duration_sec"),
            }
        )
    except Exception as exc:
        manifest.update({"status": "failed", "updated_at": utc_now(), "error": f"{type(exc).__name__}: {exc}"})
        write_json(output_path, manifest)
        raise

    write_json(output_path, manifest)
    return manifest


def _shot_signature(project: Path, shot: dict[str, Any]) -> str:
    source_frame_id = str(shot.get("source_frame_id") or shot.get("shot_id") or "")
    source = project / "video_mvp" / "shot_frames" / f"{source_frame_id}.png"
    source_fingerprint = {
        "path": source.relative_to(project).as_posix() if source.is_file() else "",
        "size": source.stat().st_size if source.is_file() else 0,
        "mtime_ns": source.stat().st_mtime_ns if source.is_file() else 0,
    }
    payload = json.dumps(
        {"pipeline_version": PIPELINE_VERSION, "shot": shot, "source": source_fingerprint},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _can_resume_shot(
    video_dir: Path,
    shot_id: str,
    signature: str,
    entry: dict[str, Any],
) -> bool:
    if entry.get("signature") != signature or entry.get("render_status") != "rendered":
        return False
    required = [
        video_dir / "shot_previews" / f"{shot_id}_preview.png",
        video_dir / "mixed_audio" / f"{shot_id}.wav",
        video_dir / "rendered_shots" / f"{shot_id}.mp4",
    ]
    if entry.get("voice_status") == "generated":
        required.append(video_dir / "generated_audio" / f"{shot_id}.wav")
    return all(path.is_file() and path.stat().st_size > 0 for path in required)
