import json
import os
import subprocess
import sys
from pathlib import Path

from config import ROOT_DIR


VIDEO_JSON_FILES = [
    "source_event_ledger.json",
    "source_event_ledger_review.json",
    "platform_script.json",
    "platform_script_review.json",
    "platform_script_semantic_review.json",
    "cold_audience_review.json",
    "shot_table.json",
    "shot_frame_prompts.json",
    "shot_frame_registry.json",
    "shot_visual_readiness_review.json",
    "asset_registry.json",
    "visual_prompts.json",
    "video_mvp_manifest.json",
]


def run_main(args, env, expected_returncode=0):
    completed = subprocess.run(
        [sys.executable, "main.py", *args],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=90,
    )
    assert completed.returncode == expected_returncode, completed.stdout + completed.stderr
    return completed


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_video_mvp_data_layer_mock_outputs_and_validate(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    run_main(["--mock"], env)
    run_main(["--video-mvp", "--mock"], env)

    project_dir = Path(env["AI_NOVEL_PROJECTS_DIR"]) / "novel_001"
    video_dir = project_dir / "video_mvp"
    assert video_dir.exists()

    for filename in VIDEO_JSON_FILES:
        assert (video_dir / filename).exists()
        load_json(video_dir / filename)

    shot_table = load_json(video_dir / "shot_table.json")
    assert shot_table["shot_count"] == len(shot_table["shots"])
    assert shot_table["shots"][0]["shot_id"] == "shot_001"
    assert shot_table["shots"][0]["required_assets"]

    registry = load_json(video_dir / "asset_registry.json")
    assert registry["asset_count"] == len(registry["assets"])
    assert registry["assets"]
    assert {asset["status"] for asset in registry["assets"]} == {"pending"}
    assert all(asset["file_path"] == "" for asset in registry["assets"])

    prompts = load_json(video_dir / "visual_prompts.json")
    assert prompts["character_prompts"]
    assert prompts["scene_prompts"]
    assert prompts["prop_prompts"]
    first_prompt = prompts["character_prompts"][0]
    assert first_prompt["chinese_description"]
    assert first_prompt["english_prompt"]

    manifest = load_json(video_dir / "video_mvp_manifest.json")
    assert manifest["status"] == "completed"
    assert [stage["stage"] for stage in manifest["stages"]] == [
        "source_event_ledger",
        "source_event_ledger_review",
        "platform_script",
        "platform_script_review",
        "platform_script_semantic_review",
        "cold_audience_review",
        "shot_table",
        "shot_frame_prompts",
        "shot_visual_readiness",
        "asset_registry",
        "visual_prompts",
    ]
    assert all(stage["status"] == "success" for stage in manifest["stages"])

    run_main(["--validate-only"], env)


def test_video_only_alias_generates_data_layer(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    run_main(["--mock"], env)
    run_main(["--video-only", "--mock"], env)

    video_dir = Path(env["AI_NOVEL_PROJECTS_DIR"]) / "novel_001" / "video_mvp"
    assert (video_dir / "shot_table.json").exists()
    assert (video_dir / "asset_registry.json").exists()
    assert (video_dir / "visual_prompts.json").exists()
    assert (video_dir / "video_mvp_manifest.json").exists()


def test_video_mvp_missing_upstream_files_returns_clear_error(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    completed = run_main(["--video-mvp", "--mock"], env, expected_returncode=1)
    output = completed.stdout + completed.stderr
    assert "Missing upstream files for Video MVP data layer" in output
    assert "chapters/chapter_001/adaptation_scene.json" in output
    assert "adaptation/asset_requirements.json" in output
