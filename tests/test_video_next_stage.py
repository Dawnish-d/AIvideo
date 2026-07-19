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
    assert "anullsrc=channel_layout=stereo:sample_rate=48000" in commands[0]
    assert manifest["audio"]["status"] == "synthetic_silence"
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


def test_voiceover_generator_writes_manifest_and_keeps_text_out_of_command(tmp_path):
    import wave

    from tools.voiceover_generator import generate_voiceover

    project_dir = create_video_project(tmp_path)
    output = project_dir / "video_mvp" / "generated_audio" / "shot_001.wav"
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        output.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(output), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 1600)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = generate_voiceover(
        project_dir,
        "shot_001",
        backend="windows",
        powershell_binary="powershell.exe",
        run_command=fake_run,
    )

    assert result["status"] == "generated"
    assert result["output_audio"] == "video_mvp/generated_audio/shot_001.wav"
    assert commands and "-EncodedCommand" in commands[0]
    assert "A tense harbor opening." not in " ".join(commands[0])
    assert load_json(project_dir / "video_mvp" / "voiceover_manifest.json")["status"] == "generated"


def test_voiceover_generator_rejects_invalid_rate_without_running(tmp_path):
    from tools.voiceover_generator import generate_voiceover

    project_dir = create_video_project(tmp_path)
    called = False

    def fake_run(command, **kwargs):
        nonlocal called
        called = True
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = generate_voiceover(project_dir, "shot_001", rate=11, run_command=fake_run)

    assert result["status"] == "failed"
    assert "between -10 and 10" in result["error"]
    assert called is False


def test_voiceover_generator_skips_silent_shot_without_falling_back_to_action(tmp_path):
    from tools.voiceover_generator import generate_voiceover

    project_dir = create_video_project(tmp_path)
    shot_table = load_json(project_dir / "video_mvp" / "shot_table.json")
    shot_table["shots"][0]["audio_type"] = "silence"
    shot_table["shots"][0]["voiceover"] = ""
    write_json(project_dir / "video_mvp" / "shot_table.json", shot_table)
    called = False

    def fake_run(command, **kwargs):
        nonlocal called
        called = True
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = generate_voiceover(project_dir, "shot_001", run_command=fake_run)

    assert result["status"] == "skipped"
    assert result["text"] == ""
    assert called is False


def test_shot_renderer_includes_voiceover_and_extends_duration(tmp_path, monkeypatch):
    import wave

    from tools.shot_renderer import render_shot

    project_dir = create_video_project(tmp_path)
    preview = project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png"
    preview.parent.mkdir(parents=True, exist_ok=True)
    pytest.importorskip("PIL.Image").new("RGB", (1080, 1920), color="black").save(preview)
    audio = project_dir / "video_mvp" / "generated_audio" / "shot_001.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(audio), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * (16000 * 6))
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"mock mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("tools.shot_renderer.shutil.which", lambda _: "ffmpeg")
    result = render_shot(project_dir, "shot_001", motion="slow_zoom_in", run_command=fake_run)

    assert result["status"] == "rendered"
    assert result["duration_sec"] == 6.2
    assert result["audio"]["status"] == "included"
    assert str(audio) in commands[0]
    assert "loudnorm=I=-16:TP=-1.5:LRA=11" in commands[0]
    assert "d=155" in commands[0][commands[0].index("-vf") + 1]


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


@pytest.mark.parametrize(
    ("motion", "expected"),
    [
        ("slow_zoom_out", "if(eq(on,0),1.04"),
        ("pan_left", "(iw-iw/zoom)*(1-min(on/124,1))"),
        ("pan_right", "(iw-iw/zoom)*min(on/124,1)"),
    ],
)
def test_renderer_supports_varied_cinematic_motion(tmp_path, monkeypatch, motion, expected):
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
    result = render_shot(project_dir, "shot_001", motion=motion, run_command=fake_run)

    assert result["status"] == "rendered"
    assert expected in commands[0][commands[0].index("-vf") + 1]
    assert result["motion"]["type"] == motion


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


def test_static_composer_full_frame_uses_story_image_and_not_mock_layers(tmp_path):
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path, create_images=False)
    frame = project_dir / "video_mvp" / "shot_frames" / "shot_001.png"
    frame.parent.mkdir(parents=True, exist_ok=True)
    pytest.importorskip("PIL.Image").new("RGB", (900, 1600), color=(30, 90, 120)).save(frame)

    plan = ShotStaticComposerAgent(project_dir).run("shot_001", layout="full_frame")

    assert plan["layout"] == "full_frame"
    assert plan["missing_assets"] == []
    assert plan["layers"] == [
        {
            "type": "shot_frame",
            "asset_id": "shot_001_full_frame",
            "source_path": "video_mvp/shot_frames/shot_001.png",
            "placement": {
                "mode": "cover",
                "x": 0,
                "y": 0,
                "width": 1080,
                "height": 1920,
                "zoom": 1.0,
                "focus_x": 0.5,
                "focus_y": 0.5,
            },
        }
    ]
    assert pytest.importorskip("PIL.Image").open(project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png").size == (1080, 1920)
    assert load_json(project_dir / "video_mvp" / "composition_plans" / "shot_001.json")["layout"] == "full_frame"


def test_static_composer_wraps_full_frame_subtitles_without_leading_punctuation(tmp_path):
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    agent = ShotStaticComposerAgent(project_dir)

    lines = agent._wrap_text("甲" * 22 + "，" + "乙" * 22 + "。", 22)

    assert lines == ["甲" * 22 + "，", "乙" * 22 + "。"]
    assert all(line[0] not in "，。！？；：、,.!?;:）】》」』…" for line in lines)


def test_static_composer_honors_explicit_empty_subtitle(tmp_path):
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    agent = ShotStaticComposerAgent(tmp_path)

    subtitle = agent._subtitle(
        {"subtitle": "", "voiceover": "do not fall back", "action": "do not expose action text"},
        "full_frame",
    )

    assert subtitle["text"] == ""


def test_shot_sound_designer_mixes_ambience_and_cue(tmp_path):
    from types import SimpleNamespace

    from tools.shot_sound_designer import design_shot_sound

    project_dir = create_video_project(tmp_path)
    table_path = project_dir / "video_mvp" / "shot_table.json"
    table = load_json(table_path)
    table["shots"][0]["render_duration_sec"] = 2.5
    table["shots"][0]["ambience"] = "weathered_harbor"
    table["shots"][0]["sound_cues"] = ["rope_pull"]
    write_json(table_path, table)
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        output = Path(command[-1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"wav")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = design_shot_sound(project_dir, "shot_001", ffmpeg_binary="ffmpeg", run_command=fake_run)

    assert result["status"] == "mixed"
    assert result["sound_cues"] == ["rope_pull"]
    assert "anoisesrc=color=pink" in " ".join(commands[0])


def test_platform_script_reviewer_rejects_long_silent_causal_montage():
    from agents.video.platform_script_reviewer_agent import PlatformScriptReviewerAgent

    reviewer = object.__new__(PlatformScriptReviewerAgent)
    beats = [
        {
            "beat_id": f"beat_{index:03d}",
            "narrative_role": "action",
            "duration_sec": 2.2,
            "audio": {"type": "silence", "text": ""},
        }
        for index in range(1, 4)
    ]

    assert reviewer._narrative_bridge_failures(beats) == [
        "beat_001..beat_003: 3 silent beats / 6.60s"
    ]


def test_platform_script_reviewer_allows_short_silent_emphasis_between_bridges():
    from agents.video.platform_script_reviewer_agent import PlatformScriptReviewerAgent

    reviewer = object.__new__(PlatformScriptReviewerAgent)
    beats = [
        {
            "beat_id": "beat_001",
            "narrative_role": "decision",
            "duration_sec": 2.0,
            "audio": {"type": "internal", "text": "只要他回头一秒。"},
        },
        {
            "beat_id": "beat_002",
            "narrative_role": "action",
            "duration_sec": 1.8,
            "audio": {"type": "silence", "text": ""},
        },
        {
            "beat_id": "beat_003",
            "narrative_role": "action",
            "duration_sec": 1.8,
            "audio": {"type": "silence", "text": ""},
        },
        {
            "beat_id": "beat_004",
            "narrative_role": "reversal",
            "duration_sec": 2.6,
            "audio": {"type": "internal", "text": "里面不是补给。"},
        },
    ]

    assert reviewer._narrative_bridge_failures(beats) == []


def test_platform_script_planner_extracts_failed_audio_bridge_window():
    from agents.video.platform_script_planner_agent import PlatformScriptPlannerAgent

    planner = object.__new__(PlatformScriptPlannerAgent)
    review = {
        "checks": [
            {
                "name": "audio_causal_bridges",
                "status": "failed",
                "details": ["beat_006..beat_012: 7 silent beats / 15.20s"],
            }
        ]
    }

    assert planner._audio_bridge_failure_ids(review, {"beats": []}) == {
        f"beat_{index:03d}" for index in range(6, 13)
    }


def test_shot_table_motion_uses_authored_chinese_camera_grammar():
    from agents.video.platform_shot_table_builder_agent import PlatformShotTableBuilderAgent

    builder = object.__new__(PlatformShotTableBuilderAgent)

    assert builder._motion("缓慢横扫", 2) == "pan_right"
    assert builder._motion("手持急摇", 9) == "pan_left"
    assert builder._motion("快切跟拍", 12) == "pan_right"
    assert builder._motion("轻推特写", 14) == "slow_zoom_in"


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


def test_cold_audience_reviewer_mock_writes_schema_valid_review(tmp_path):
    from agents.video.cold_audience_reviewer_agent import ColdAudienceReviewerAgent

    project_dir = tmp_path / "projects" / "novel_001"
    write_json(
        project_dir / "video_mvp" / "platform_script.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "beats": [{"beat_id": "beat_001", "visual_action": "林昼看向海港。"}],
            "ending": {"text": "林昼拿到了海图。"},
        },
    )

    review = ColdAudienceReviewerAgent(project_dir, use_mock=True).run()

    assert review["status"] == "passed"
    assert review["score"] == 100
    assert review["open_loop_count"] == 1
    assert (project_dir / "video_mvp" / "cold_audience_review.json").exists()


def test_cold_audience_reviewer_rejects_multiple_major_open_loops(tmp_path, monkeypatch):
    from agents.video.cold_audience_reviewer_agent import ColdAudienceReviewerAgent

    project_dir = tmp_path / "projects" / "novel_001"
    write_json(
        project_dir / "video_mvp" / "platform_script.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "beats": [{"beat_id": "beat_001", "visual_action": "林昼拿起绳索。"}],
            "ending": {"text": "海面发光，登记台又关闭了。"},
        },
    )
    agent = ColdAudienceReviewerAgent(project_dir, use_mock=False)
    monkeypatch.setattr(
        agent,
        "_run_llm",
        lambda _script: {
            "status": "passed",
            "score": 100,
            "summary": "Viewer understands the basic action.",
            "audience_answers": {
                "protagonist": "林昼",
                "setting": "海港",
                "immediate_goal": "拿绳索",
                "stakes": "无法离港",
                "obstacle": "资源不足",
                "tactic": "趁乱拿取",
                "outcome": "拿到绳索",
                "unresolved_question": "海面为何发光，登记台何时重开？",
            },
            "open_loop_count": 2,
            "issues": [],
            "strengths": ["Action is visible."],
        },
    )

    review = agent.run()

    assert review["status"] == "failed"
    assert any(issue["category"] == "open_loop_overload" for issue in review["issues"])


def test_frame_prompt_builder_rebinds_exact_events_and_reserves_duplicate_for_later_beat(tmp_path):
    from agents.video.platform_shot_frame_prompt_builder_agent import PlatformShotFramePromptBuilderAgent

    project_dir = tmp_path / "projects" / "novel_001"
    frame = project_dir / "video_mvp" / "shot_frames" / "legacy_cut.png"
    frame.parent.mkdir(parents=True, exist_ok=True)
    frame.write_bytes(b"png")
    agent = PlatformShotFramePromptBuilderAgent(project_dir)
    records = [
        {
            "shot_id": "shot_005",
            "source_frame_id": "legacy_cut",
            "source_event_ids": ["event_017"],
            "status": "approved",
        }
    ]
    prompts = {
        "prompts": [
            {"shot_id": "shot_001", "source_event_ids": ["event_017"], "prompt_hash": "hook"},
            {"shot_id": "shot_010", "source_event_ids": ["event_017"], "prompt_hash": "chronological"},
        ]
    }

    additions = agent._exact_event_rebindings(prompts, records)

    assert [item["shot_id"] for item in additions] == ["shot_010"]
    assert additions[0]["source_frame_id"] == "legacy_cut"
    assert additions[0]["reuse_reason"] == "exact_source_event_contract"


def test_release_review_rejects_mock_storyboard_even_with_audio(tmp_path):
    import wave

    from agents.video.shot_quality_reviewer_agent import ShotQualityReviewerAgent
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path)
    video_dir = project_dir / "video_mvp"
    ShotStaticComposerAgent(project_dir).run("shot_001", layout="storyboard")
    registry = load_json(video_dir / "asset_registry.json")
    for asset in registry["assets"]:
        asset["generation_backend"] = "mock"
    write_json(video_dir / "asset_registry.json", registry)
    audio = video_dir / "generated_audio" / "shot_001.wav"
    audio.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(audio), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 1600)
    output = video_dir / "rendered_shots" / "shot_001.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"mp4")
    write_json(
        video_dir / "shot_render_manifest.json",
        {"shot_id": "shot_001", "status": "rendered", "audio": {"status": "included"}},
    )

    report = ShotQualityReviewerAgent(project_dir).run("shot_001", profile="release")
    checks = {item["name"]: item for item in report["checks"]}

    assert report["profile"] == "release"
    assert report["status"] == "failed"
    assert checks["release_layout"]["status"] == "failed"
    assert checks["release_visual_assets"]["status"] == "failed"
    assert checks["release_audio"]["status"] == "passed"


def test_release_review_requires_matching_semantic_approval_for_full_frame(tmp_path):
    from agents.video.shot_quality_reviewer_agent import ShotQualityReviewerAgent
    from agents.video.shot_static_composer_agent import ShotStaticComposerAgent

    project_dir = create_video_project(tmp_path, create_images=False)
    video_dir = project_dir / "video_mvp"
    frame = video_dir / "shot_frames" / "shot_001.png"
    frame.parent.mkdir(parents=True, exist_ok=True)
    pytest.importorskip("PIL.Image").new("RGB", (900, 1600), color=(20, 80, 120)).save(frame)
    ShotStaticComposerAgent(project_dir).run("shot_001", layout="full_frame")
    output = video_dir / "rendered_shots" / "shot_001.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"mp4")
    write_json(
        video_dir / "shot_render_manifest.json",
        {"shot_id": "shot_001", "status": "rendered", "audio": {"status": "included"}},
    )

    missing_review = ShotQualityReviewerAgent(project_dir).run("shot_001", profile="release")
    missing_checks = {item["name"]: item for item in missing_review["checks"]}
    assert missing_checks["shot_required_assets_ready"]["status"] == "passed"
    assert missing_checks["release_semantic_review"]["status"] == "failed"

    write_json(
        video_dir / "semantic_reviews" / "shot_001.json",
        {
            "shot_id": "shot_001",
            "source_path": "video_mvp/shot_frames/shot_001.png",
            "status": "approved",
        },
    )
    approved = ShotQualityReviewerAgent(project_dir).run("shot_001", profile="release")
    approved_checks = {item["name"]: item for item in approved["checks"]}
    assert approved_checks["release_semantic_review"]["status"] == "passed"
    assert approved["status"] == "passed"


def test_scoped_manifests_preserve_earlier_shot_review_inputs(tmp_path, monkeypatch):
    from agents.video.shot_quality_reviewer_agent import ShotQualityReviewerAgent
    from tools.shot_renderer import render_shot

    project_dir = create_video_project(tmp_path)
    video_dir = project_dir / "video_mvp"
    preview = video_dir / "shot_previews" / "shot_001_preview.png"
    preview.parent.mkdir(parents=True, exist_ok=True)
    pytest.importorskip("PIL.Image").new("RGB", (1080, 1920), color="black").save(preview)

    def fake_run(command, **kwargs):
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("tools.shot_renderer.shutil.which", lambda _: "ffmpeg")
    render_shot(project_dir, "shot_001", run_command=fake_run)
    scoped = load_json(video_dir / "rendered_shots" / "shot_001_manifest.json")
    assert scoped["shot_id"] == "shot_001"

    write_json(video_dir / "shot_render_manifest.json", {"shot_id": "shot_999", "status": "failed"})
    write_json(
        video_dir / "composition_plans" / "shot_001.json",
        {
            "shot_id": "shot_001",
            "layout": "composite",
            "layers": [
                {
                    "asset_id": "scene_001",
                    "source_path": "video_mvp/generated_assets/scenes/scene_001.png",
                }
            ],
            "subtitle": {"text": "A tense harbor opening."},
        },
    )
    report = ShotQualityReviewerAgent(project_dir).run("shot_001", profile="structural")
    assert {item["name"]: item for item in report["checks"]}["render_status"]["status"] == "passed"
    assert load_json(video_dir / "shot_quality_reports" / "shot_001.json")["shot_id"] == "shot_001"
