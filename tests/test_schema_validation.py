import json
import os
import subprocess
import sys
from pathlib import Path

from config import ROOT_DIR
from tools.validate_project import validate_with_schema


def load_schema(name: str):
    return json.loads((ROOT_DIR / "schemas" / name).read_text(encoding="utf-8"))


def test_schema_files_load():
    schema_names = [
        "project_config_schema.json",
        "run_manifest_schema.json",
        "story_bible_schema.json",
        "character_schema.json",
        "chapter_outline_schema.json",
        "review_report_schema.json",
        "adaptation_scene_schema.json",
        "asset_requirement_schema.json",
        "source_event_ledger.schema.json",
        "source_event_ledger_review.schema.json",
        "platform_script.schema.json",
        "platform_script_draft.schema.json",
        "platform_script_review.schema.json",
        "platform_script_semantic_review.schema.json",
        "cold_audience_review.schema.json",
        "platform_script_issue_adjudication.schema.json",
        "platform_dialogue_timing_revision.schema.json",
        "shot_table.schema.json",
        "shot_frame_prompts.schema.json",
        "shot_frame_registry.schema.json",
        "shot_visual_readiness_review.schema.json",
        "shot_plan.schema.json",
        "missing_assets.schema.json",
        "asset_registry.schema.json",
        "visual_prompts.schema.json",
        "composition_plan.schema.json",
        "shot_review.schema.json",
        "final_video_plan.schema.json",
        "video_mvp_manifest.schema.json",
    ]
    for name in schema_names:
        assert load_schema(name)["type"] == "object"


def test_mock_review_schema_valid():
    data = {
        "chapter_id": "chapter_001",
        "version": "draft_v1",
        "overall_score": 80,
        "scores": {
            "plot_logic": 8,
            "character_consistency": 8,
            "style_consistency": 8,
            "tension": 8,
            "readability": 8,
            "adaptation_value": 9,
            "originality_risk": 8,
        },
        "problems": [
            {
                "type": "pacing",
                "severity": "medium",
                "location": "middle",
                "problem": "节奏可加强",
                "suggestion": "增加动作细节",
            }
        ],
        "revision_instruction": "修改一次",
    }
    assert validate_with_schema(data, load_schema("review_report_schema.json")) == []


def test_mock_workflow_creates_basic_outputs(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)
    completed = subprocess.run(
        [sys.executable, "main.py", "--mock"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    project_dir = Path(env["AI_NOVEL_PROJECTS_DIR"]) / "novel_001"
    assert (project_dir / "story_bible.json").exists()
    assert (project_dir / "chapters/chapter_001/final.md").exists()
    assert (project_dir / "adaptation/asset_requirements.json").exists()
    assert (project_dir / "debug/diagnostic_report.md").exists()


def test_stop_after_keeps_completed_stage_success(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)
    completed = subprocess.run(
        [sys.executable, "main.py", "--mock", "--stop-after", "reviewer"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    manifest = json.loads((Path(env["AI_NOVEL_PROJECTS_DIR"]) / "novel_001" / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "stopped"
    reviewer = next(stage for stage in manifest["stages"] if stage["stage"] == "reviewer")
    assert reviewer["status"] == "success"


def test_chapter_outputs_are_near_target_length(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)
    completed = subprocess.run(
        [sys.executable, "main.py", "--mock"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    project_dir = Path(env["AI_NOVEL_PROJECTS_DIR"]) / "novel_001"
    for rel_path in ["chapters/chapter_001/draft_v1.md", "chapters/chapter_001/final.md"]:
        text = (project_dir / rel_path).read_text(encoding="utf-8")
        assert len("".join(text.split())) >= 1900


def test_resume_logs_overwrite_true(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)
    first = subprocess.run(
        [sys.executable, "main.py", "--mock"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert first.returncode == 0, first.stdout + first.stderr
    resumed = subprocess.run(
        [sys.executable, "main.py", "--mock", "--resume-from", "reviser"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr
    project_dir = Path(env["AI_NOVEL_PROJECTS_DIR"]) / "novel_001"
    events = [
        json.loads(line)
        for line in (project_dir / "logs/generation_log.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    reviser_success = [event for event in events if event["stage"] == "reviser" and event["status"] == "success"]
    assert reviser_success
    assert reviser_success[-1]["overwrite"] is True


def test_story_and_character_match_word_required_fields(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)
    completed = subprocess.run(
        [sys.executable, "main.py", "--mock"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    project_dir = Path(env["AI_NOVEL_PROJECTS_DIR"]) / "novel_001"
    story = json.loads((project_dir / "story_bible.json").read_text(encoding="utf-8"))
    for field in [
        "title",
        "logline",
        "genre",
        "theme",
        "tone",
        "target_reader",
        "world_type",
        "core_hook",
        "main_conflict",
        "ending_direction",
        "protagonist_arc",
        "main_characters",
        "forbidden_elements",
        "adaptation_notes",
    ]:
        assert field in story
    assert isinstance(story["genre"], list)

    character = json.loads((project_dir / "characters/character_001.json").read_text(encoding="utf-8"))
    for field in [
        "character_id",
        "name",
        "role",
        "age",
        "identity",
        "appearance",
        "personality",
        "goal",
        "fear",
        "secret",
        "relationship",
        "voice_style",
        "visual_adaptation",
    ]:
        assert field in character
    assert len(character["visual_adaptation"]["required_expressions"]) >= 4
    assert len(character["visual_adaptation"]["required_poses"]) >= 4
