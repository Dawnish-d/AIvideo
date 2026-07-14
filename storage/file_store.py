from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dir(path: str | Path) -> Path:
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    return target


def ensure_parent(path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def read_text(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def write_text(path: str | Path, content: str) -> Path:
    target = ensure_parent(path)
    target.write_text(content, encoding="utf-8")
    return target


def read_json(path: str | Path) -> Any:
    return json.loads(read_text(path))


def write_json(path: str | Path, data: Any) -> Path:
    target = ensure_parent(path)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def append_jsonl(path: str | Path, data: dict[str, Any]) -> Path:
    target = ensure_parent(path)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False) + "\n")
    return target


def copy_file(source: str | Path, target: str | Path) -> Path:
    source_path = Path(source)
    target_path = ensure_parent(target)
    shutil.copyfile(source_path, target_path)
    return target_path


def relative_strings(project_dir: str | Path, paths: list[str]) -> list[str]:
    return [str(Path(project_dir) / path).replace("\\", "/") for path in paths]


def init_project_dirs(project_dir: str | Path) -> None:
    root = Path(project_dir)
    for rel in [
        "characters",
        "outlines",
        "chapters/chapter_001",
        "adaptation",
        "logs",
        "debug/stage_snapshots",
        "debug/failed_raw_outputs",
    ]:
        ensure_dir(root / rel)
    for rel in [
        "logs/generation_log.jsonl",
        "logs/prompt_history.jsonl",
        "logs/llm_raw_responses.jsonl",
        "logs/validation_log.jsonl",
    ]:
        write_text(root / rel, "")
    write_text(root / "logs/error_report.md", "# Error Report\n\nNo errors recorded.\n")


def append_error(project_dir: str | Path, message: str, details: str | None = None) -> None:
    path = Path(project_dir) / "logs" / "error_report.md"
    current = ""
    if path.exists():
        current = read_text(path)
        if "No errors recorded." in current:
            current = "# Error Report\n"
    block = f"\n## {utc_now()}\n\n{message}\n"
    if details:
        block += f"\n```text\n{details}\n```\n"
    write_text(path, current.rstrip() + "\n" + block)


def append_generation_log(
    project_dir: str | Path,
    run_id: str,
    stage: str,
    agent: str,
    status: str,
    input_files: list[str] | None = None,
    output_files: list[str] | None = None,
    duration_seconds: float = 0,
    error: str | None = None,
    **extra: Any,
) -> None:
    event = {
        "timestamp": utc_now(),
        "run_id": run_id,
        "stage": stage,
        "agent": agent,
        "input_files": input_files or [],
        "output_files": output_files or [],
        "status": status,
        "duration_seconds": round(duration_seconds, 3),
        "error": error,
    }
    event.update(extra)
    append_jsonl(Path(project_dir) / "logs" / "generation_log.jsonl", event)


def append_validation_log(
    project_dir: str | Path,
    run_id: str,
    stage: str,
    file: str,
    schema: str,
    valid: bool,
    errors: list[str] | None = None,
) -> None:
    append_jsonl(
        Path(project_dir) / "logs" / "validation_log.jsonl",
        {
            "timestamp": utc_now(),
            "run_id": run_id,
            "stage": stage,
            "file": file,
            "schema": schema,
            "valid": valid,
            "errors": errors or [],
        },
    )


def load_manifest(project_dir: str | Path) -> dict[str, Any]:
    path = Path(project_dir) / "run_manifest.json"
    if not path.exists():
        return {}
    return read_json(path)


def save_manifest(project_dir: str | Path, manifest: dict[str, Any]) -> None:
    write_json(Path(project_dir) / "run_manifest.json", manifest)


def update_manifest_stage(project_dir: str | Path, stage: str, **updates: Any) -> None:
    manifest = load_manifest(project_dir)
    if not manifest:
        return
    manifest["current_stage"] = stage
    for item in manifest.get("stages", []):
        if item.get("stage") == stage:
            item.update(updates)
            break
    save_manifest(project_dir, manifest)

