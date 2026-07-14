from __future__ import annotations

import os
import time
import traceback
import uuid
from argparse import Namespace
from pathlib import Path
from typing import Any, Callable

from agents.video import (
    AssetRegistryBuilderAgent,
    ShotTableBuilderAgent,
    VisualPromptBuilderAgent,
)
from config import PROJECT_DIR, PROJECT_ID, ROOT_DIR, VIDEO_MVP_JSON_SCHEMA_MAP
from storage.file_store import (
    append_error,
    append_jsonl,
    append_validation_log,
    ensure_dir,
    read_json,
    utc_now,
    write_json,
)
from tools.validate_project import validate_with_schema


VIDEO_INPUT_FILES = [
    "chapters/chapter_001/adaptation_scene.json",
    "adaptation/asset_requirements.json",
]


VIDEO_STAGE_NAMES = {
    "shot_table": "ShotTableBuilderAgent",
    "asset_registry": "AssetRegistryBuilderAgent",
    "visual_prompts": "VisualPromptBuilderAgent",
}


def generate_video_mvp(args: Namespace) -> int:
    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    video_dir = project_dir / "video_mvp"
    run_id = str(uuid.uuid4())
    manifest_created = False

    try:
        _check_upstream_inputs(project_dir)
        _init_video_dirs(video_dir)
        _init_video_manifest(video_dir, run_id)
        manifest_created = True

        shot_table_builder = ShotTableBuilderAgent(project_dir, video_dir, use_mock=True)
        _run_stage(
            project_dir,
            video_dir,
            run_id,
            shot_table_builder.stage_id,
            shot_table_builder.agent_name,
            shot_table_builder.input_files,
            shot_table_builder.output_files,
            shot_table_builder.run,
        )

        registry_builder = AssetRegistryBuilderAgent(project_dir, video_dir, use_mock=True)
        _run_stage(
            project_dir,
            video_dir,
            run_id,
            registry_builder.stage_id,
            registry_builder.agent_name,
            registry_builder.input_files,
            registry_builder.output_files,
            registry_builder.run,
        )

        prompt_builder = VisualPromptBuilderAgent(project_dir, video_dir, use_mock=True)
        _run_stage(
            project_dir,
            video_dir,
            run_id,
            prompt_builder.stage_id,
            prompt_builder.agent_name,
            prompt_builder.input_files,
            prompt_builder.output_files,
            prompt_builder.run,
        )

        _finish_video_manifest(video_dir, "completed")
        _validate_stage_outputs(project_dir, video_dir, run_id, ["video_mvp/video_mvp_manifest.json"])
        print(f"Completed video MVP: {video_dir}")
        return 0
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if manifest_created:
            _finish_video_manifest(video_dir, "failed", error)
        if project_dir.exists():
            append_error(project_dir, "Video MVP workflow failed.", error + "\n" + traceback.format_exc())
        print(f"Failed: {error}")
        return 1


def _check_upstream_inputs(project_dir: Path) -> None:
    missing = [rel_path for rel_path in VIDEO_INPUT_FILES if not (project_dir / rel_path).exists()]
    if missing:
        missing_text = ", ".join(missing)
        raise RuntimeError(
            "Missing upstream files for Video MVP data layer: "
            f"{missing_text}. Please run the adaptation stage first, for example: "
            "python main.py --mock or python main.py --resume-from adaptation."
        )


def _init_video_dirs(video_dir: Path) -> None:
    for rel_path in [
        "logs",
        "debug",
    ]:
        ensure_dir(video_dir / rel_path)


def _init_video_manifest(video_dir: Path, run_id: str) -> None:
    manifest = {
        "project_id": PROJECT_ID,
        "run_id": run_id,
        "started_at": utc_now(),
        "finished_at": None,
        "status": "running",
        "current_stage": "",
        "stages": [
            {
                "stage": stage_id,
                "agent": agent_name,
                "status": "pending",
                "started_at": None,
                "finished_at": None,
                "input_files": [],
                "output_files": [],
                "error": None,
            }
            for stage_id, agent_name in VIDEO_STAGE_NAMES.items()
        ],
    }
    write_json(video_dir / "video_mvp_manifest.json", manifest)


def _run_stage(
    project_dir: Path,
    video_dir: Path,
    run_id: str,
    stage_id: str,
    agent_name: str,
    input_files: list[str],
    output_files: list[str],
    action: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    started = time.perf_counter()
    _update_video_manifest(
        video_dir,
        stage_id,
        status="running",
        started_at=utc_now(),
        input_files=input_files,
        output_files=output_files,
        error=None,
    )
    _append_video_log(video_dir, run_id, stage_id, agent_name, "started", input_files, output_files)
    try:
        result = action()
        _validate_stage_outputs(project_dir, video_dir, run_id, output_files)
        duration = time.perf_counter() - started
        _update_video_manifest(video_dir, stage_id, status="success", finished_at=utc_now(), error=None)
        _append_video_log(video_dir, run_id, stage_id, agent_name, "success", input_files, output_files, duration)
        print(f"[video_mvp] {agent_name} success")
        return result
    except Exception as exc:
        duration = time.perf_counter() - started
        error = f"{type(exc).__name__}: {exc}"
        _update_video_manifest(video_dir, stage_id, status="failed", finished_at=utc_now(), error=error)
        _append_video_log(video_dir, run_id, stage_id, agent_name, "failed", input_files, output_files, duration, error)
        write_json(
            video_dir / "debug" / f"{stage_id}_failure.json",
            {
                "timestamp": utc_now(),
                "stage": stage_id,
                "agent": agent_name,
                "error": error,
                "traceback": traceback.format_exc(),
            },
        )
        raise


def _validate_stage_outputs(project_dir: Path, video_dir: Path, run_id: str, output_files: list[str]) -> None:
    for output_file in output_files:
        schema_name = VIDEO_MVP_JSON_SCHEMA_MAP.get(output_file)
        if not schema_name:
            continue
        file_path = project_dir / output_file
        data = read_json(file_path)
        schema = read_json(ROOT_DIR / "schemas" / schema_name)
        errors = validate_with_schema(data, schema)
        append_validation_log(project_dir, run_id, "video_mvp_validate", output_file, schema_name, not errors, errors)
        if errors:
            raise RuntimeError(f"{output_file} failed schema validation: {errors}")


def _update_video_manifest(video_dir: Path, stage_id: str, **updates: Any) -> None:
    manifest_path = video_dir / "video_mvp_manifest.json"
    manifest = read_json(manifest_path)
    manifest["current_stage"] = stage_id
    for item in manifest.get("stages", []):
        if item.get("stage") == stage_id:
            item.update(updates)
            break
    write_json(manifest_path, manifest)


def _finish_video_manifest(video_dir: Path, status: str, error: str | None = None) -> None:
    manifest_path = video_dir / "video_mvp_manifest.json"
    manifest = read_json(manifest_path)
    manifest["status"] = status
    manifest["finished_at"] = utc_now()
    if error:
        manifest["error"] = error
    write_json(manifest_path, manifest)


def _append_video_log(
    video_dir: Path,
    run_id: str,
    stage_id: str,
    agent_name: str,
    status: str,
    input_files: list[str],
    output_files: list[str],
    duration_seconds: float = 0,
    error: str | None = None,
) -> None:
    append_jsonl(
        video_dir / "logs" / "video_mvp_generation_log.jsonl",
        {
            "timestamp": utc_now(),
            "run_id": run_id,
            "stage": stage_id,
            "agent": agent_name,
            "status": status,
            "input_files": input_files,
            "output_files": output_files,
            "duration_seconds": round(duration_seconds, 3),
            "error": error,
        },
    )
