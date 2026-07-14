import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from config import ROOT_DIR


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def create_video_project(tmp_path: Path, *, create_images: bool = True) -> Path:
    project_dir = tmp_path / "projects" / "novel_001"
    video_dir = project_dir / "video_mvp"
    now = "2026-07-10T00:00:00+00:00"
    assets = []
    for asset_id, asset_type in [
        ("scene_001", "scene"),
        ("character_001", "character"),
        ("prop_001", "prop"),
    ]:
        relative = Path("video_mvp") / "generated_assets" / f"{asset_type}s" / f"{asset_id}.png"
        assets.append(
            {
                "asset_id": asset_id,
                "asset_type": asset_type,
                "name": asset_id,
                "description": f"{asset_type} test asset",
                "priority": "high",
                "status": "generated" if create_images else "pending",
                "file_path": relative.as_posix() if create_images else "",
                "source": "test",
                "reusable": True,
                "created_at": now,
            }
        )
    write_json(
        video_dir / "shot_table.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": now,
            "shot_count": 1,
            "shots": [
                {
                    "shot_id": "shot_001",
                    "scene_id": "scene_001",
                    "duration_sec": 4,
                    "location": "harbor",
                    "characters": ["character_001"],
                    "action": "The protagonist looks toward the harbor.",
                    "emotion": "tense",
                    "props": ["prop_001"],
                    "camera": "medium shot",
                    "voiceover": "A tense harbor opening.",
                    "required_assets": ["scene_001", "character_001", "prop_001"],
                }
            ],
        },
    )
    write_json(
        video_dir / "asset_registry.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": now,
            "asset_count": len(assets),
            "assets": assets,
        },
    )
    write_json(
        video_dir / "visual_prompts.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": now,
            "character_prompts": [],
            "scene_prompts": [],
            "prop_prompts": [],
            "prompt_count": 0,
        },
    )
    if create_images:
        image = pytest.importorskip("PIL.Image")
        colors = [(25, 55, 90), (180, 140, 90), (80, 160, 120)]
        for asset, color in zip(assets, colors):
            output = project_dir / asset["file_path"]
            output.parent.mkdir(parents=True, exist_ok=True)
            image.new("RGB", (768, 1344), color=color).save(output)
    return project_dir


def test_export_project_excludes_sensitive_and_runtime_paths(tmp_path):
    from tools.export_project import export_project

    root = tmp_path / "ai_novel_system"
    (root / "agents").mkdir(parents=True)
    (root / "agents" / "example.py").write_text("x = 1\n", encoding="utf-8")
    (root / "main.py").write_text("print('ok')\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=never-read\n", encoding="utf-8")
    (root / "projects" / "novel_001").mkdir(parents=True)
    (root / "projects" / "novel_001" / "result.json").write_text("{}", encoding="utf-8")
    archive = export_project(root, root / "exports" / "share.zip")

    import zipfile

    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
    assert "main.py" in names
    assert "agents/example.py" in names
    assert not any(name == ".env" or name.startswith("projects/") for name in names)


def test_video_clean_removes_only_temporary_outputs(tmp_path):
    from tools.video_clean import clean_video_temporary_files

    project_dir = create_video_project(tmp_path, create_images=False)
    video_dir = project_dir / "video_mvp"
    for directory in ["generated_assets", "shot_previews", "rendered_shots"]:
        (video_dir / directory).mkdir(parents=True, exist_ok=True)
        (video_dir / directory / "temporary.txt").write_text("temporary", encoding="utf-8")
    for filename in ["composition_plan.json", "shot_render_manifest.json", "shot_quality_report.json"]:
        (video_dir / filename).write_text("{}", encoding="utf-8")

    clean_video_temporary_files(project_dir)
    clean_video_temporary_files(project_dir)

    assert not any((video_dir / name).exists() for name in ["generated_assets", "shot_previews", "rendered_shots"])
    assert not any((video_dir / name).exists() for name in ["composition_plan.json", "shot_render_manifest.json", "shot_quality_report.json"])
    assert (video_dir / "shot_table.json").exists()
    assert (video_dir / "asset_registry.json").exists()
    assert (video_dir / "visual_prompts.json").exists()


def test_generate_assets_filters_by_type_and_limit(tmp_path):
    project_dir = create_video_project(tmp_path, create_images=False)
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    completed = subprocess.run(
        [sys.executable, "main.py", "--generate-assets", "--mock", "--asset-type", "scene", "--limit", "1"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assets = {item["asset_id"]: item for item in load_json(project_dir / "video_mvp" / "asset_registry.json")["assets"]}
    assert assets["scene_001"]["status"] == "generated"
    assert assets["scene_001"]["generation_params"]["backend"] == "mock"
    assert assets["character_001"]["status"] == "pending"
    assert assets["prop_001"]["status"] == "pending"


def test_generate_assets_unknown_asset_id_is_clear_error(tmp_path):
    create_video_project(tmp_path, create_images=False)
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    completed = subprocess.run(
        [sys.executable, "main.py", "--generate-assets", "--mock", "--asset-id", "does_not_exist"],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=90,
    )
    assert completed.returncode == 1
    assert "Asset ID not found: does_not_exist" in completed.stdout


def test_static_composer_writes_vertical_preview_and_plan(tmp_path):
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    result = ShotStaticComposerAgent(project_dir).run("shot_001")
    preview = project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png"
    plan = load_json(project_dir / "video_mvp" / "composition_plan.json")
    image = pytest.importorskip("PIL.Image")

    assert result["shot_id"] == "shot_001"
    assert preview.exists()
    assert image.open(preview).size == (1080, 1920)
    assert plan["output_path"] == "video_mvp/shot_previews/shot_001_preview.png"
    assert plan["missing_assets"] == []


def test_static_composer_records_missing_asset_without_crashing(tmp_path):
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    registry_path = project_dir / "video_mvp" / "asset_registry.json"
    registry = load_json(registry_path)
    registry["assets"] = [item for item in registry["assets"] if item["asset_id"] != "prop_001"]
    registry["asset_count"] = len(registry["assets"])
    write_json(registry_path, registry)

    ShotStaticComposerAgent(project_dir).run("shot_001")
    plan = load_json(project_dir / "video_mvp" / "composition_plan.json")
    assert any(item["asset_id"] == "prop_001" for item in plan["missing_assets"])
    assert (project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png").exists()


def test_static_composer_does_not_mark_source_scene_id_missing_when_registry_scene_exists(tmp_path):
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    shot_table_path = project_dir / "video_mvp" / "shot_table.json"
    shot_table = load_json(shot_table_path)
    shot_table["shots"][0]["scene_id"] = "C001_S001"
    write_json(shot_table_path, shot_table)

    plan = ShotStaticComposerAgent(project_dir).run("shot_001")
    assert plan["missing_assets"] == []


def test_shot_renderer_writes_manifest_and_uses_ffmpeg_command(tmp_path, monkeypatch):
    from tools.shot_renderer import render_shot

    project_dir = create_video_project(tmp_path)
    preview_dir = project_dir / "video_mvp" / "shot_previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    preview = preview_dir / "shot_001_preview.png"
    pytest.importorskip("PIL.Image").new("RGB", (1080, 1920), color="black").save(preview)
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"mock mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("tools.shot_renderer.shutil.which", lambda _: "ffmpeg")
    result = render_shot(project_dir, "shot_001", run_command=fake_run)
    manifest = load_json(project_dir / "video_mvp" / "shot_render_manifest.json")

    assert result["status"] == "rendered"
    assert manifest["status"] == "rendered"
    assert commands and "-t" in commands[0] and "5" in commands[0]
    assert (project_dir / "video_mvp" / "rendered_shots" / "shot_001.mp4").exists()


def test_shot_renderer_writes_failed_manifest_without_ffmpeg(tmp_path, monkeypatch):
    from tools.shot_renderer import render_shot

    project_dir = create_video_project(tmp_path)
    preview_dir = project_dir / "video_mvp" / "shot_previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    pytest.importorskip("PIL.Image").new("RGB", (1080, 1920), color="black").save(preview_dir / "shot_001_preview.png")
    monkeypatch.setattr("tools.shot_renderer.shutil.which", lambda _: None)

    result = render_shot(project_dir, "shot_001")
    assert result["status"] == "failed"
    assert "FFmpeg was not found" in result["error"]
    assert load_json(project_dir / "video_mvp" / "shot_render_manifest.json")["status"] == "failed"


def test_quality_reviewer_passes_complete_output_and_warns_for_missing_preview(tmp_path):
    from agents.video.shot_quality_reviewer_agent import ShotQualityReviewerAgent
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    ShotStaticComposerAgent(project_dir).run("shot_001")
    video_dir = project_dir / "video_mvp"
    output = video_dir / "rendered_shots" / "shot_001.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"mock mp4")
    write_json(
        video_dir / "shot_render_manifest.json",
        {
            "project_id": "novel_001",
            "shot_id": "shot_001",
            "input_preview": "video_mvp/shot_previews/shot_001_preview.png",
            "output_video": "video_mvp/rendered_shots/shot_001.mp4",
            "duration_sec": 5,
            "fps": 25,
            "width": 1080,
            "height": 1920,
            "backend": "ffmpeg",
            "status": "rendered",
            "error": None,
        },
    )

    passed = ShotQualityReviewerAgent(project_dir).run("shot_001")
    assert passed["status"] == "passed"
    assert (video_dir / "shot_quality_report.json").exists()

    (video_dir / "shot_previews" / "shot_001_preview.png").unlink()
    warning = ShotQualityReviewerAgent(project_dir).run("shot_001")
    assert warning["status"] in {"warning", "failed"}


def create_shot_scoped_project(tmp_path: Path) -> Path:
    project_dir = create_video_project(tmp_path, create_images=False)
    video_dir = project_dir / "video_mvp"
    registry_path = video_dir / "asset_registry.json"
    registry = load_json(registry_path)
    now = "2026-07-10T00:00:00+00:00"
    for asset_id, asset_type in [
        ("character_002", "character"),
        ("prop_002", "prop"),
        ("audio_001", "audio"),
        ("scene_002", "scene"),
    ]:
        registry["assets"].append(
            {
                "asset_id": asset_id,
                "asset_type": asset_type,
                "name": asset_id,
                "description": f"{asset_type} test asset",
                "priority": "medium",
                "status": "pending",
                "file_path": "",
                "source": "test",
                "reusable": asset_type != "audio",
                "created_at": now,
            }
        )
    registry["asset_count"] = len(registry["assets"])
    write_json(registry_path, registry)
    shot_table_path = video_dir / "shot_table.json"
    shot_table = load_json(shot_table_path)
    shot = shot_table["shots"][0]
    shot["characters"] = ["character_001", "character_002"]
    shot["props"] = ["prop_001", "prop_002"]
    shot["required_assets"] = ["character_001", "character_002", "scene_001", "prop_001", "prop_002", "audio_001"]
    write_json(shot_table_path, shot_table)
    return project_dir


def run_cli(args: list[str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)
    return subprocess.run(
        [sys.executable, "main.py", *args],
        cwd=ROOT_DIR,
        env=env,
        text=True,
        capture_output=True,
        timeout=90,
    )


def test_generate_assets_shot_id_only_processes_required_assets(tmp_path):
    project_dir = create_shot_scoped_project(tmp_path)
    completed = run_cli(["--generate-assets", "--mock", "--shot-id", "shot_001"], tmp_path)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assets = {item["asset_id"]: item for item in load_json(project_dir / "video_mvp" / "asset_registry.json")["assets"]}
    for asset_id in ["character_001", "character_002", "scene_001", "prop_001", "prop_002"]:
        assert assets[asset_id]["status"] == "generated"
    assert assets["audio_001"]["status"] == "skipped"
    assert assets["scene_002"]["status"] == "pending"


def test_generate_assets_shot_id_filters_type_limit_and_membership(tmp_path):
    project_dir = create_shot_scoped_project(tmp_path)
    completed = run_cli(["--generate-assets", "--mock", "--shot-id", "shot_001", "--asset-type", "prop"], tmp_path)

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assets = {item["asset_id"]: item for item in load_json(project_dir / "video_mvp" / "asset_registry.json")["assets"]}
    assert assets["prop_001"]["status"] == "generated"
    assert assets["prop_002"]["status"] == "generated"
    assert assets["character_001"]["status"] == "pending"

    limited_project = create_shot_scoped_project(tmp_path / "limited")
    limited = run_cli(["--generate-assets", "--mock", "--shot-id", "shot_001", "--limit", "1"], tmp_path / "limited")
    limited_assets = {item["asset_id"]: item for item in load_json(limited_project / "video_mvp" / "asset_registry.json")["assets"]}
    assert limited.returncode == 0, limited.stdout + limited.stderr
    assert sum(item["status"] != "pending" for item in limited_assets.values()) == 1

    not_member = run_cli(["--generate-assets", "--mock", "--shot-id", "shot_001", "--asset-id", "scene_002"], tmp_path)
    assert not_member.returncode == 1
    assert "does not belong to shot shot_001" in not_member.stdout


def test_generate_assets_unknown_shot_id_is_clear_error(tmp_path):
    create_shot_scoped_project(tmp_path)
    completed = run_cli(["--generate-assets", "--mock", "--shot-id", "shot_404"], tmp_path)

    assert completed.returncode == 1
    assert "Shot ID not found: shot_404" in completed.stdout


def test_video_clean_include_legacy_video_removes_only_legacy_outputs(tmp_path):
    from tools.video_clean import clean_video_temporary_files

    project_dir = create_video_project(tmp_path, create_images=False)
    video_dir = project_dir / "video_mvp"
    legacy_files = ["shot_plan.json", "missing_assets.json", "shot_review.json", "final_video_plan.json", "composition_old.json", "legacy_notes.json"]
    for filename in legacy_files:
        (video_dir / filename).write_text("{}", encoding="utf-8")

    clean_video_temporary_files(project_dir)
    assert all((video_dir / filename).exists() for filename in legacy_files)
    clean_video_temporary_files(project_dir, include_legacy_video=True)
    clean_video_temporary_files(project_dir, include_legacy_video=True)
    assert not any((video_dir / filename).exists() for filename in legacy_files)
    assert (video_dir / "shot_table.json").exists()
    assert (video_dir / "asset_registry.json").exists()


def test_renderer_prefers_ffmpeg_binary_environment_and_records_motion(tmp_path, monkeypatch):
    from tools.shot_renderer import render_shot

    project_dir = create_video_project(tmp_path)
    preview = project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png"
    preview.parent.mkdir(parents=True, exist_ok=True)
    pytest.importorskip("PIL.Image").new("RGB", (1080, 1920), color="black").save(preview)
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"mock mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setenv("FFMPEG_BINARY", "workspace-ffmpeg.exe")
    monkeypatch.setattr("tools.shot_renderer.shutil.which", lambda _: "path-ffmpeg.exe")
    result = render_shot(project_dir, "shot_001", motion="slow_zoom_in", run_command=fake_run)

    assert result["status"] == "rendered"
    assert commands[0][0] == "workspace-ffmpeg.exe"
    video_filter = commands[0][commands[0].index("-vf") + 1]
    assert "zoompan" in video_filter
    assert "x='iw/2-(iw/zoom/2)'" in video_filter
    assert "y='ih/2-(ih/zoom/2)'" in video_filter
    assert result["motion"] == {"type": "slow_zoom_in", "duration_sec": 5, "fps": 25}


def test_renderer_uses_path_when_ffmpeg_binary_is_not_configured(tmp_path, monkeypatch):
    from tools.shot_renderer import render_shot

    project_dir = create_video_project(tmp_path)
    preview = project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png"
    preview.parent.mkdir(parents=True, exist_ok=True)
    pytest.importorskip("PIL.Image").new("RGB", (1080, 1920), color="black").save(preview)

    def fake_run(command, **kwargs):
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"mock mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.delenv("FFMPEG_BINARY", raising=False)
    monkeypatch.setattr("tools.shot_renderer.shutil.which", lambda _: "path-ffmpeg.exe")
    result = render_shot(project_dir, "shot_001", motion="none", run_command=fake_run)

    assert result["status"] == "rendered"
    assert result["motion"]["type"] == "none"


def test_static_composer_defaults_to_storyboard_and_keeps_composite_available(tmp_path):
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    agent = ShotStaticComposerAgent(project_dir)
    storyboard = agent.run("shot_001")
    composite = agent.run("shot_001", layout="composite")

    assert storyboard["layout"] == "storyboard"
    assert composite["layout"] == "composite"
    assert pytest.importorskip("PIL.Image").open(project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png").size == (1080, 1920)


def test_quality_reviewer_separates_composition_layers_from_required_asset_readiness(tmp_path):
    from agents.video.shot_quality_reviewer_agent import ShotQualityReviewerAgent
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_shot_scoped_project(tmp_path)
    registry_path = project_dir / "video_mvp" / "asset_registry.json"
    registry = load_json(registry_path)
    for item in registry["assets"]:
        if item["asset_id"] in {"scene_001", "character_001", "prop_001"}:
            item["status"] = "generated"
            image_path = project_dir / "video_mvp" / "generated_assets" / f"{item['asset_type']}s" / f"{item['asset_id']}.png"
            image_path.parent.mkdir(parents=True, exist_ok=True)
            pytest.importorskip("PIL.Image").new("RGB", (768, 1344), color="black").save(image_path)
            item["file_path"] = image_path.relative_to(project_dir).as_posix()
        if item["asset_id"] == "audio_001":
            item["status"] = "skipped"
    write_json(registry_path, registry)
    ShotStaticComposerAgent(project_dir).run("shot_001")
    output = project_dir / "video_mvp" / "rendered_shots" / "shot_001.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"mp4")
    write_json(project_dir / "video_mvp" / "shot_render_manifest.json", {"shot_id": "shot_001", "status": "rendered"})

    report = ShotQualityReviewerAgent(project_dir).run("shot_001")
    checks = {check["name"]: check for check in report["checks"]}
    assert checks["composition_layer_files_exist"]["status"] == "passed"
    assert checks["shot_required_assets_ready"]["status"] == "warning"
    assert report["status"] == "warning"


def test_quality_reviewer_recommends_ffmpeg_binary_for_failed_render(tmp_path):
    from agents.video.shot_quality_reviewer_agent import ShotQualityReviewerAgent
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    ShotStaticComposerAgent(project_dir).run("shot_001")
    write_json(
        project_dir / "video_mvp" / "shot_render_manifest.json",
        {"shot_id": "shot_001", "status": "failed", "error": "FFmpeg was not found."},
    )

    report = ShotQualityReviewerAgent(project_dir).run("shot_001")
    checks = {check["name"]: check for check in report["checks"]}
    assert checks["render_status"]["status"] == "failed"
    assert report["status"] == "failed"
    assert "Install FFmpeg or set FFMPEG_BINARY." in report["recommendations"]
