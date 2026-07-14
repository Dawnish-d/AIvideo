import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import agents.base_agent as base_agent_module
from agents.adaptation_extractor import AdaptationExtractorAgent
from agents.base_agent import BaseAgent
from config import ROOT_DIR
from llm_client import LLMResult
from storage.file_store import init_project_dirs, read_json
from tools.validate_project import validate_project
from workflows.generate_first_chapter import init_manifest


class RetryStoryAgent(BaseAgent):
    agent_name = "RetryStoryAgent"
    stage_id = "story_bible"
    prompt_filename = "story_bible_prompt.md"
    input_files = []
    output_files = ["story_bible.json"]
    expect_json = True
    schema_filename = "story_bible_schema.json"


class RetryAdaptationAgent(AdaptationExtractorAgent):
    input_files = []


def valid_story_bible() -> dict:
    return {
        "title": "Back Note",
        "logline": "A student finds a warning note and must survive the night.",
        "genre": ["campus suspense"],
        "theme": "Curiosity has a cost.",
        "tone": "tense and visual",
        "target_reader": "young suspense readers",
        "world_type": "modern fictional campus",
        "core_hook": "Do not look back tonight.",
        "main_conflict": "The protagonist wants truth but every clue increases danger.",
        "ending_direction": "End chapter one with a strong hook.",
        "protagonist_arc": "From rational denial to accepting danger.",
        "main_characters": ["character_001"],
        "forbidden_elements": ["no gore", "no real school names"],
        "adaptation_notes": {
            "adaptation_priority": True,
            "preferred_scene_count_per_chapter": 3,
            "preferred_character_count_per_scene": 1,
            "visual_style": "tense and cinematic",
        },
        "chapters": [
            {
                "chapter_id": "chapter_001",
                "title": "Back Note",
                "goal": "Introduce the warning note and first impossible event.",
            }
        ],
    }


def valid_adaptation_payload() -> dict:
    return {
        "adaptation_scene": {
            "chapter_id": "chapter_001",
            "adaptation_scenes": [
                {
                    "scene_id": "chapter_001_scene_001",
                    "duration_estimate": "45s",
                    "location": "dorm room",
                    "characters": ["character_001"],
                    "action": "The protagonist finds the warning note.",
                    "emotion": "uneasy",
                    "dialogue": "Do not look back?",
                    "camera": "Close-up on the note, then a slow push to the protagonist.",
                    "assets": ["warning note", "desk lamp"],
                }
            ],
        },
        "asset_requirements": {
            "chapter_id": "chapter_001",
            "required_assets": {
                "characters": [
                    {
                        "character_id": "character_001",
                        "poses": ["standing", "reading note"],
                        "expressions": ["confused", "afraid"],
                        "priority": "high",
                    }
                ],
                "scenes": [
                    {
                        "scene_id": "dorm_room_night",
                        "description": "A quiet dorm room at night.",
                        "priority": "high",
                    }
                ],
                "props": [
                    {
                        "prop_id": "warning_note",
                        "description": "A folded warning note.",
                        "priority": "high",
                    }
                ],
                "audio": [
                    {
                        "type": "foley",
                        "description": "Distant footsteps in a hallway.",
                        "priority": "medium",
                    }
                ],
            },
        },
    }


def prepare_project(project_dir: Path) -> str:
    run_id = "test-run"
    init_project_dirs(project_dir)
    init_manifest(project_dir, run_id)
    return run_id


def llm_result(payload: dict) -> LLMResult:
    raw = json.dumps(payload, ensure_ascii=False)
    return LLMResult(raw, raw, payload, True, None)


def test_agent_retries_once_after_schema_error(tmp_path, monkeypatch):
    project_dir = tmp_path / "projects" / "novel_001"
    run_id = prepare_project(project_dir)
    invalid = deepcopy(valid_story_bible())
    invalid["tone"] = ["tense", "visual"]
    responses = [llm_result(invalid), llm_result(valid_story_bible())]
    prompts: list[str] = []

    def fake_call_llm(*args, **kwargs):
        prompts.append(args[3])
        return responses.pop(0)

    monkeypatch.setattr(base_agent_module, "call_llm", fake_call_llm)

    assert RetryStoryAgent(project_dir, run_id, use_mock=False).run() is True
    saved = read_json(project_dir / "story_bible.json")
    assert saved["tone"] == "tense and visual"
    assert len(prompts) == 2
    assert "SCHEMA VALIDATION ERRORS" in prompts[1]
    assert "story_bible_schema.json" in prompts[1]

    validation_events = [
        json.loads(line)
        for line in (project_dir / "logs" / "validation_log.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    story_events = [event for event in validation_events if event["stage"] == "story_bible"]
    assert [event["valid"] for event in story_events] == [False, True]


def test_agent_fails_when_schema_retry_is_still_invalid(tmp_path, monkeypatch):
    project_dir = tmp_path / "projects" / "novel_001"
    run_id = prepare_project(project_dir)
    invalid = deepcopy(valid_story_bible())
    invalid.pop("title")
    responses = [llm_result(invalid), llm_result(invalid)]

    def fake_call_llm(*args, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr(base_agent_module, "call_llm", fake_call_llm)

    assert RetryStoryAgent(project_dir, run_id, use_mock=False).run() is False
    manifest = read_json(project_dir / "run_manifest.json")
    story_stage = next(stage for stage in manifest["stages"] if stage["stage"] == "story_bible")
    assert story_stage["status"] == "failed"
    assert (project_dir / "debug" / "failed_raw_outputs" / "story_bible_RetryStoryAgent_raw.txt").exists()


def test_adaptation_agent_retries_combined_schema_error(tmp_path, monkeypatch):
    project_dir = tmp_path / "projects" / "novel_001"
    run_id = prepare_project(project_dir)
    invalid = {
        "adaptation_scene": {"chapter_id": "chapter_001"},
        "asset_requirements": {"chapter_id": "chapter_001"},
    }
    responses = [llm_result(invalid), llm_result(valid_adaptation_payload())]
    prompts: list[str] = []

    def fake_call_llm(*args, **kwargs):
        prompts.append(args[3])
        return responses.pop(0)

    monkeypatch.setattr(base_agent_module, "call_llm", fake_call_llm)

    assert RetryAdaptationAgent(project_dir, run_id, use_mock=False).run() is True
    assert (project_dir / "chapters" / "chapter_001" / "adaptation_scene.json").exists()
    assert (project_dir / "adaptation" / "asset_requirements.json").exists()
    assert "adaptation_scene_schema.json" in prompts[1]
    assert "asset_requirement_schema.json" in prompts[1]


def test_validate_project_rejects_failed_manifest_even_with_old_outputs(tmp_path):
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
    manifest_path = project_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["status"] = "failed"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    result = validate_project(project_dir, write_log=False)
    assert result["valid"] is False
    assert result["manifest_errors"] == ["run_manifest status is failed."]
