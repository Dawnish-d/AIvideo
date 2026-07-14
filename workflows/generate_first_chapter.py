from __future__ import annotations

import os
import time
import traceback
import uuid
from argparse import Namespace
from pathlib import Path
from typing import Any

from agents import (
    AdaptationExtractorAgent,
    CharacterBuilderAgent,
    ChapterWriterAgent,
    OutlinePlannerAgent,
    ReviewerAgent,
    ReviserAgent,
    StoryBibleBuilderAgent,
)
from config import (
    AGENT_STAGE_IDS,
    ALL_STAGE_IDS,
    INPUT_PATH,
    PROJECT_DIR,
    PROJECT_ID,
    REQUIRED_INPUT_FIELDS,
    ROOT_DIR,
    STAGE_AGENT_NAMES,
)
from storage.file_store import (
    append_error,
    append_generation_log,
    copy_file,
    init_project_dirs,
    load_manifest,
    read_json,
    save_manifest,
    update_manifest_stage,
    utc_now,
    write_json,
)
from tools.diagnose_project import diagnose_project
from tools.validate_project import validate_project


AGENT_CLASSES = {
    "story_bible": StoryBibleBuilderAgent,
    "character": CharacterBuilderAgent,
    "outline": OutlinePlannerAgent,
    "chapter_writer": ChapterWriterAgent,
    "reviewer": ReviewerAgent,
    "reviser": ReviserAgent,
    "adaptation": AdaptationExtractorAgent,
}


def init_manifest(project_dir: Path, run_id: str) -> dict[str, Any]:
    manifest = {
        "project_id": PROJECT_ID,
        "run_id": run_id,
        "started_at": utc_now(),
        "finished_at": None,
        "status": "running",
        "current_stage": "",
        "low_score_needs_human_review": False,
        "stages": [],
    }
    for stage in ALL_STAGE_IDS:
        manifest["stages"].append(
            {
                "stage": stage,
                "agent": STAGE_AGENT_NAMES[stage],
                "status": "pending",
                "started_at": None,
                "finished_at": None,
                "input_files": [],
                "output_files": [],
                "error": None,
                "needs_human_review": False,
            }
        )
    save_manifest(project_dir, manifest)
    return manifest


def finish_manifest(project_dir: Path, status: str) -> None:
    manifest = read_json(project_dir / "run_manifest.json")
    manifest["status"] = status
    manifest["finished_at"] = utc_now()
    save_manifest(project_dir, manifest)


def load_and_validate_input() -> dict[str, Any]:
    if not INPUT_PATH.exists():
        raise RuntimeError(f"Input file not found: {INPUT_PATH}")
    data = read_json(INPUT_PATH)
    missing = [field for field in REQUIRED_INPUT_FIELDS if field not in data]
    if missing:
        raise RuntimeError(f"input/project_input.json missing required fields: {missing}")
    return data


def write_project_config(project_dir: Path, input_data: dict[str, Any]) -> None:
    config = {"project_id": PROJECT_ID, **input_data}
    write_json(project_dir / "project_config.json", config)


def mark_stage(project_dir: Path, run_id: str, stage: str, status: str, reason: str | None = None) -> None:
    update_manifest_stage(
        project_dir,
        stage,
        status=status,
        started_at=utc_now(),
        finished_at=utc_now(),
        error=reason,
    )
    append_generation_log(
        project_dir,
        run_id,
        stage,
        STAGE_AGENT_NAMES[stage],
        status,
        [],
        [],
        0,
        reason,
    )


def stop_if_requested(project_dir: Path, run_id: str, stage: str, stop_after: str | None) -> bool:
    if stop_after != stage:
        return False
    reason = f"stop-after reached after {stage}"
    manifest = load_manifest(project_dir)
    manifest["status"] = "stopped"
    manifest["current_stage"] = stage
    manifest["finished_at"] = utc_now()
    save_manifest(project_dir, manifest)
    append_generation_log(
        project_dir,
        run_id,
        stage,
        STAGE_AGENT_NAMES[stage],
        "stopped",
        [],
        [],
        0,
        reason,
    )
    diagnose_project(project_dir, partial_reason=reason)
    print(f"Stopped after stage: {stage}")
    return True


def run_agent_stage(project_dir: Path, run_id: str, stage: str, args: Namespace) -> bool:
    agent = AGENT_CLASSES[stage](project_dir, run_id, use_mock=args.mock, debug=args.debug)
    return agent.run()


def run_validation_stage(project_dir: Path, run_id: str) -> bool:
    started = time.perf_counter()
    update_manifest_stage(project_dir, "validate", status="running", started_at=utc_now(), error=None)
    append_generation_log(project_dir, run_id, "validate", "ValidateProject", "started")
    result = validate_project(project_dir, run_id=run_id, write_log=True, require_diagnostic=False)
    status = "success" if result["valid"] else "failed"
    error = None if result["valid"] else str(result)
    update_manifest_stage(project_dir, "validate", status=status, finished_at=utc_now(), error=error)
    append_generation_log(
        project_dir,
        run_id,
        "validate",
        "ValidateProject",
        status,
        [],
        [],
        time.perf_counter() - started,
        error,
    )
    return bool(result["valid"])


def run_diagnose_stage(project_dir: Path, run_id: str) -> None:
    started = time.perf_counter()
    update_manifest_stage(project_dir, "diagnose", status="running", started_at=utc_now(), error=None)
    append_generation_log(project_dir, run_id, "diagnose", "DiagnoseProject", "started")
    diagnose_project(project_dir)
    update_manifest_stage(project_dir, "diagnose", status="success", finished_at=utc_now(), error=None)
    append_generation_log(
        project_dir,
        run_id,
        "diagnose",
        "DiagnoseProject",
        "success",
        [],
        [str(project_dir / "debug" / "diagnostic_report.md")],
        time.perf_counter() - started,
    )


def check_resume_inputs(project_dir: Path, stage: str) -> None:
    if stage not in AGENT_CLASSES:
        return
    agent = AGENT_CLASSES[stage](project_dir, run_id="", use_mock=True)
    missing = [str(path) for path in agent.abs_input_files() if not path.exists()]
    if missing:
        raise RuntimeError(f"--resume-from {stage} is missing upstream files: {missing}")


def handle_review_threshold(project_dir: Path, run_id: str, args: Namespace) -> bool:
    review_path = project_dir / "chapters/chapter_001/review_v1.json"
    if not review_path.exists():
        raise RuntimeError("review_v1.json was not generated.")
    review = read_json(review_path)
    if "overall_score" not in review:
        raise RuntimeError("review_v1.json missing overall_score.")
    score = int(review["overall_score"])
    if score >= 85:
        copy_file(
            project_dir / "chapters/chapter_001/draft_v1.md",
            project_dir / "chapters/chapter_001/final.md",
        )
        mark_stage(project_dir, run_id, "reviser", "skipped", "score >= 85")
        return True

    if score < 70:
        manifest = read_json(project_dir / "run_manifest.json")
        manifest["low_score_needs_human_review"] = True
        for item in manifest.get("stages", []):
            if item.get("stage") == "reviser":
                item["needs_human_review"] = True
        save_manifest(project_dir, manifest)
        append_generation_log(
            project_dir,
            run_id,
            "reviewer",
            "ReviewerAgent",
            "warning",
            [],
            [str(review_path)],
            0,
            None,
            warning="low_score_needs_human_review",
        )

    return run_agent_stage(project_dir, run_id, "reviser", args)


def generate_first_chapter(args: Namespace) -> int:
    project_dir = Path(os.environ.get("AI_NOVEL_PROJECT_DIR", PROJECT_DIR))
    run_id = str(uuid.uuid4())
    init_project_dirs(project_dir)
    init_manifest(project_dir, run_id)

    try:
        if args.stop_after and args.stop_after not in ALL_STAGE_IDS:
            raise RuntimeError(f"Unknown --stop-after stage: {args.stop_after}")
        if args.resume_from and args.resume_from not in AGENT_STAGE_IDS:
            raise RuntimeError(f"Unknown --resume-from stage: {args.resume_from}")

        input_data = load_and_validate_input()
        write_project_config(project_dir, input_data)

        if not args.mock and not os.environ.get("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is not set. Use --mock or configure the environment variable.")

        start_index = 0
        if args.resume_from:
            check_resume_inputs(project_dir, args.resume_from)
            start_index = AGENT_STAGE_IDS.index(args.resume_from)

        reviser_handled = False
        for stage in AGENT_STAGE_IDS[start_index:]:
            if stage == "reviser" and reviser_handled:
                continue
            if stage == "reviser":
                if not run_agent_stage(project_dir, run_id, "reviser", args):
                    print("Failed at stage: reviser")
                    finish_manifest(project_dir, "failed")
                    diagnose_project(project_dir)
                    return 1
                reviser_handled = True
                if stop_if_requested(project_dir, run_id, "reviser", args.stop_after):
                    return 0
                continue
            if not run_agent_stage(project_dir, run_id, stage, args):
                print(f"Failed at stage: {stage}")
                finish_manifest(project_dir, "failed")
                diagnose_project(project_dir)
                return 1
            if stop_if_requested(project_dir, run_id, stage, args.stop_after):
                return 0

            if stage == "reviewer":
                if not handle_review_threshold(project_dir, run_id, args):
                    print("Failed at stage: reviser")
                    finish_manifest(project_dir, "failed")
                    diagnose_project(project_dir)
                    return 1
                reviser_handled = True
                if stop_if_requested(project_dir, run_id, "reviser", args.stop_after):
                    return 0

        if args.stop_after == "validate":
            if not run_validation_stage(project_dir, run_id):
                print("Failed at stage: validate")
                finish_manifest(project_dir, "failed")
                diagnose_project(project_dir)
                return 1
            stop_if_requested(project_dir, run_id, "validate", args.stop_after)
            return 0

        if not run_validation_stage(project_dir, run_id):
            print("Failed at stage: validate")
            finish_manifest(project_dir, "failed")
            diagnose_project(project_dir)
            return 1
        finish_manifest(project_dir, "completed")
        run_diagnose_stage(project_dir, run_id)
        if args.stop_after == "diagnose":
            stop_if_requested(project_dir, run_id, "diagnose", args.stop_after)
            return 0
        finish_manifest(project_dir, "completed")
        print(f"Completed project: {project_dir}")
        return 0
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        append_error(project_dir, "Workflow failed.", error + "\n" + traceback.format_exc())
        finish_manifest(project_dir, "failed")
        diagnose_project(project_dir)
        print(f"Failed: {error}")
        return 1
