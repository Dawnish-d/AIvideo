import json
import os
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from config import ROOT_DIR
from tools.web_console import (
    ARTIFACTS,
    INDEX_HTML,
    SETTINGS_HTML,
    VIDEO_HTML,
    JobManager,
    TOKEN_HEADER,
    create_server,
    validate_web_host,
)


TEST_TOKEN = "test-token"


def valid_input() -> dict:
    return {
        "mode": "user_guided",
        "genre": "campus suspense",
        "basic_idea": "A student finds a note warning him not to look back.",
        "main_character": "ordinary college student",
        "style": "tense, visual, concise",
        "target_reader": "young suspense readers",
        "adaptation_priority": True,
        "chapter_count": 1,
        "forbidden_elements": ["no gore", "no real school names"],
    }


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def create_video_outputs(project_dir: Path) -> None:
    video_dir = project_dir / "video_mvp"
    write_json(
        video_dir / "video_mvp_manifest.json",
        {
            "status": "completed",
            "stages": [
                {"stage": "shot_table", "agent": "ShotTableBuilderAgent", "status": "success"},
                {"stage": "asset_registry", "agent": "AssetRegistryBuilderAgent", "status": "success"},
                {"stage": "visual_prompts", "agent": "VisualPromptBuilderAgent", "status": "success"},
            ],
        },
    )
    write_json(
        video_dir / "shot_table.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": "2026-01-01T00:00:00+00:00",
            "shot_count": 1,
            "shots": [
                {
                    "shot_id": "shot_001",
                    "scene_id": "scene_001",
                    "duration_sec": 4,
                    "location": "dock",
                    "characters": ["character_001"],
                    "action": "Opening shot",
                    "emotion": "tense",
                    "props": ["prop_001"],
                    "camera": "slow push in",
                    "voiceover": "Opening shot",
                    "required_assets": ["scene_001", "character_001"],
                }
            ],
        },
    )
    write_json(
        video_dir / "asset_registry.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": "2026-01-01T00:00:00+00:00",
            "asset_count": 2,
            "assets": [
                {
                    "asset_id": "scene_001",
                    "asset_type": "scene",
                    "name": "scene_001",
                    "description": "dock",
                    "priority": "high",
                    "status": "pending",
                    "file_path": "",
                    "source": "asset_requirements.required_assets.scenes",
                    "reusable": True,
                    "created_at": "2026-01-01T00:00:00+00:00",
                },
                {
                    "asset_id": "character_001",
                    "asset_type": "character",
                    "name": "character_001",
                    "description": "main character",
                    "priority": "high",
                    "status": "pending",
                    "file_path": "",
                    "source": "asset_requirements.required_assets.characters",
                    "reusable": True,
                    "created_at": "2026-01-01T00:00:00+00:00",
                },
            ],
        },
    )
    write_json(
        video_dir / "visual_prompts.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": "2026-01-01T00:00:00+00:00",
            "character_prompts": [],
            "scene_prompts": [],
            "prop_prompts": [],
            "prompt_count": 0,
        },
    )


@pytest.fixture()
def web_api(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_API_MODE", raising=False)
    manager = JobManager(
        root_dir=ROOT_DIR,
        input_path=tmp_path / "input" / "project_input.json",
        project_dir=tmp_path / "projects" / "novel_001",
        env_path=tmp_path / ".env",
        access_token=TEST_TOKEN,
    )
    server = create_server("127.0.0.1", 0, manager)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    try:
        yield f"http://{host}:{port}", manager
    finally:
        if manager.job_status()["status"] == "running":
            manager.cancel_job()
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def request_json(base_url: str, path: str, payload: dict | None = None, token: str | None = TEST_TOKEN) -> dict:
    data = None
    method = "GET"
    headers = {}
    if token is not None:
        headers[TOKEN_HEADER] = token
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        method = "POST"
        headers["Content-Type"] = "application/json"
    request = Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    with urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def error_json(error: HTTPError) -> dict:
    return json.loads(error.read().decode("utf-8"))


def wait_for_job(base_url: str, timeout_seconds: int = 60) -> dict:
    deadline = time.time() + timeout_seconds
    job = {}
    while time.time() < deadline:
        job = request_json(base_url, "/api/job")
        if job["status"] != "running":
            return job
        time.sleep(0.25)
    return job


def write_video_mvp_sample(project_dir: Path) -> None:
    video_dir = project_dir / "video_mvp"
    (video_dir / "logs").mkdir(parents=True)
    (video_dir / "video_mvp_manifest.json").write_text(
        json.dumps(
            {
                "project_id": "novel_001",
                "run_id": "test-run",
                "status": "completed",
                "current_stage": "visual_prompts",
                "stages": [
                    {"stage": "shot_table", "agent": "ShotTableBuilderAgent", "status": "success"},
                    {"stage": "asset_registry", "agent": "AssetRegistryBuilderAgent", "status": "success"},
                    {"stage": "visual_prompts", "agent": "VisualPromptBuilderAgent", "status": "success"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (video_dir / "shot_table.json").write_text(
        json.dumps(
            {
                "project_id": "novel_001",
                "chapter_id": "chapter_001",
                "created_at": "2026-01-01T00:00:00+00:00",
                "shot_count": 1,
                "shots": [
                    {
                        "shot_id": "shot_001",
                        "scene_id": "scene_001",
                        "duration_sec": 4,
                        "location": "dock",
                        "characters": ["character_001"],
                        "action": "Opening dock shot",
                        "emotion": "tense",
                        "props": ["prop_001"],
                        "camera": "slow push in",
                        "voiceover": "Opening dock shot",
                        "required_assets": ["scene_dock", "character_001_standing"],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (video_dir / "asset_registry.json").write_text(
        json.dumps(
            {
                "project_id": "novel_001",
                "chapter_id": "chapter_001",
                "created_at": "2026-01-01T00:00:00+00:00",
                "asset_count": 2,
                "assets": [
                    {
                        "asset_id": "scene_dock",
                        "asset_type": "scene",
                        "name": "scene_dock",
                        "description": "dock background",
                        "priority": "high",
                        "status": "pending",
                        "file_path": "",
                        "source": "asset_requirements.required_assets.scenes",
                        "reusable": True,
                        "created_at": "2026-01-01T00:00:00+00:00",
                    },
                    {
                        "asset_id": "character_001_standing",
                        "asset_type": "character",
                        "name": "character_001_standing",
                        "description": "main character standing",
                        "priority": "high",
                        "status": "pending",
                        "file_path": "",
                        "source": "asset_requirements.required_assets.characters",
                        "reusable": True,
                        "created_at": "2026-01-01T00:00:00+00:00",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (video_dir / "visual_prompts.json").write_text(
        json.dumps(
            {
                "project_id": "novel_001",
                "chapter_id": "chapter_001",
                "created_at": "2026-01-01T00:00:00+00:00",
                "character_prompts": [
                    {
                        "prompt_id": "prompt_character_001_standing",
                        "asset_id": "character_001_standing",
                        "asset_type": "character",
                        "name": "character_001_standing",
                        "chinese_description": "角色资产",
                        "english_prompt": "character design sheet",
                        "source_shot_ids": ["shot_001"],
                    }
                ],
                "scene_prompts": [],
                "prop_prompts": [],
                "prompt_count": 1,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (video_dir / "logs" / "video_mvp_generation_log.jsonl").write_text("", encoding="utf-8")


def test_state_returns_input_and_artifact_metadata(web_api):
    base_url, _manager = web_api
    state = request_json(base_url, "/api/state")
    assert state["input"]["mode"] == "user_guided"
    assert "story_bible" in state["stage_ids"]
    assert any(item["name"] == "final" for item in state["artifacts"])
    assert state["openai_key_configured"] is False
    assert "settings" in state


def test_api_requires_valid_token(web_api):
    base_url, _manager = web_api
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/state", token="wrong")
    assert error.value.code == 403
    assert "token" in error_json(error.value)["error"]


def test_json_responses_include_security_headers(web_api):
    base_url, _manager = web_api
    request = Request(f"{base_url}/api/state", headers={TOKEN_HEADER: TEST_TOKEN})
    with urlopen(request, timeout=10) as response:
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Cache-Control"] == "no-store"


def test_save_input_writes_project_input_json(web_api):
    base_url, manager = web_api
    saved = request_json(base_url, "/api/input", valid_input())
    assert saved["ok"] is True
    on_disk = json.loads(Path(manager.input_path).read_text(encoding="utf-8"))
    assert on_disk["genre"] == "campus suspense"
    assert on_disk["forbidden_elements"] == ["no gore", "no real school names"]


def test_request_body_too_large_returns_400(web_api):
    base_url, _manager = web_api
    payload = {**valid_input(), "basic_idea": "x" * (257 * 1024)}
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/input", payload)
    assert error.value.code == 400
    assert "请求体过大" in error_json(error.value)["error"]


def test_artifact_rejects_unknown_or_unsafe_name(web_api):
    base_url, _manager = web_api
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/artifact?name=../../secret")
    assert error.value.code == 400


def test_artifact_cannot_read_env(web_api):
    base_url, manager = web_api
    manager.env_path.write_text("OPENAI_API_KEY=test-secret\n", encoding="utf-8")
    assert all(item["path"] != ".env" for item in ARTIFACTS.values())
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/artifact?name=.env")
    assert error.value.code == 400


def test_artifact_reads_allowed_json_file(web_api):
    base_url, manager = web_api
    manager.project_dir.mkdir(parents=True)
    manifest_path = manager.project_dir / "run_manifest.json"
    manifest_path.write_text(json.dumps({"status": "completed"}, ensure_ascii=False), encoding="utf-8")

    artifact = request_json(base_url, "/api/artifact?name=manifest")
    assert artifact["name"] == "manifest"
    assert artifact["truncated"] is False
    assert '"status": "completed"' in artifact["content"]


def test_artifact_invalid_json_returns_warning(web_api):
    base_url, manager = web_api
    manager.project_dir.mkdir(parents=True)
    (manager.project_dir / "run_manifest.json").write_text("{not json", encoding="utf-8")
    artifact = request_json(base_url, "/api/artifact?name=manifest")
    assert artifact["content"] == "{not json"
    assert "不是合法 JSON" in artifact["warning"]


def test_artifact_large_file_is_truncated(web_api):
    base_url, manager = web_api
    target = manager.project_dir / "logs" / "generation_log.jsonl"
    target.parent.mkdir(parents=True)
    target.write_text("x" * (1024 * 1024 + 10), encoding="utf-8")
    artifact = request_json(base_url, "/api/artifact?name=generation_log")
    assert artifact["truncated"] is True
    assert "前 1MB" in artifact["warning"]
    assert len(artifact["content"].encode("utf-8")) == 1024 * 1024


def test_web_run_mock_generates_completed_project(web_api):
    base_url, manager = web_api
    request_json(base_url, "/api/input", valid_input())
    started = request_json(base_url, "/api/run", {"mode": "mock"})
    assert started["status"] == "running"
    assert started["job_id"].startswith("job_")

    job = wait_for_job(base_url)
    assert job["status"] == "completed", job.get("output") or job.get("error")
    manifest = json.loads((manager.project_dir / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert (manager.project_dir / "chapters" / "chapter_001" / "final.md").exists()


def test_repeated_start_returns_409(web_api):
    base_url, manager = web_api
    manager.start_command(["-c", "import time; time.sleep(20)"], "long")
    time.sleep(0.3)
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/run", {"mode": "mock"})
    assert error.value.code == 409
    assert "已有任务正在运行" in error_json(error.value)["error"]
    manager.cancel_job()


def test_real_llm_without_api_key_returns_400(web_api):
    base_url, _manager = web_api
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/run", {"mode": "real"})
    assert error.value.code == 400
    assert "未检测到 OPENAI_API_KEY" in error_json(error.value)["error"]


def test_cancel_no_job_returns_400(web_api):
    base_url, _manager = web_api
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/cancel", {})
    assert error.value.code == 400
    assert "没有正在运行" in error_json(error.value)["error"]


def test_cancel_running_job(web_api):
    base_url, manager = web_api
    manager.start_command(["-c", "import time; time.sleep(20)"], "long")
    time.sleep(0.3)
    cancelled = request_json(base_url, "/api/cancel", {})
    assert cancelled["status"] == "cancelled"
    assert cancelled["can_cancel"] is False


def test_host_validation_rejects_public_binding():
    assert validate_web_host("127.0.0.1") == "127.0.0.1"
    assert validate_web_host("localhost") == "localhost"
    with pytest.raises(ValueError):
        validate_web_host("0.0.0.0")


def test_stage_rendering_does_not_use_dynamic_inner_html():
    assert "innerHTML" not in INDEX_HTML
    assert "innerHTML" not in VIDEO_HTML
    assert "textContent" in INDEX_HTML
    assert "textContent" in VIDEO_HTML


def test_homepage_links_to_separate_settings_page():
    assert 'id="apiPanel"' not in INDEX_HTML
    assert 'id="openAppSettings"' in INDEX_HTML
    assert "APP 设置" in INDEX_HTML
    assert "OPENAI_BASE_URL" in SETTINGS_HTML
    assert "OPENAI_API_MODE" in SETTINGS_HTML


def test_homepage_links_to_separate_video_page():
    assert 'id="openVideoMvp"' in INDEX_HTML
    assert "视频化 MVP" in INDEX_HTML
    assert 'id="videoPage"' not in INDEX_HTML
    assert 'id="videoPage"' in VIDEO_HTML
    assert "生成数据层" in VIDEO_HTML
    assert "视觉提示词" in VIDEO_HTML


def test_settings_page_requires_token(web_api):
    base_url, _manager = web_api
    request = Request(f"{base_url}/settings")
    with urlopen(request, timeout=10) as response:
        html = response.read().decode("utf-8")
    assert "缺少 token" in html

    request = Request(f"{base_url}/settings?token={TEST_TOKEN}")
    with urlopen(request, timeout=10) as response:
        html = response.read().decode("utf-8")
    assert "<title>APP 设置</title>" in html


def test_video_page_requires_token(web_api):
    base_url, _manager = web_api
    request = Request(f"{base_url}/video")
    with urlopen(request, timeout=10) as response:
        html = response.read().decode("utf-8")
    assert "缺少 token" in html

    request = Request(f"{base_url}/video?token={TEST_TOKEN}")
    with urlopen(request, timeout=10) as response:
        html = response.read().decode("utf-8")
    assert "<title>视频化 MVP</title>" in html
    assert 'id="videoPage"' in html


def test_video_state_missing_outputs_returns_not_generated(web_api):
    base_url, _manager = web_api
    state = request_json(base_url, "/api/video/state")
    assert state["exists"] is False
    assert state["summary"]["status"] == "not_generated"
    assert state["summary"]["shot_count"] == 0
    assert any(item["name"] == "shot_table" and item["exists"] is False for item in state["artifacts"])


def test_video_state_returns_summary_and_artifact_metadata(web_api):
    base_url, manager = web_api
    write_video_mvp_sample(manager.project_dir)

    state = request_json(base_url, "/api/video/state")

    assert state["exists"] is True
    assert state["summary"]["status"] == "completed"
    assert state["summary"]["shot_count"] == 1
    assert state["summary"]["asset_count"] == 2
    assert state["summary"]["pending_asset_count"] == 2
    assert state["summary"]["prompt_count"] == 1
    assert state["shots"][0]["shot_id"] == "shot_001"
    assert state["shots"][0]["layer_count"] == 0
    assert state["shots"][0]["preview_exists"] is False
    assert any(item["name"] == "visual_prompts" and item["exists"] is True for item in state["artifacts"])


def test_video_state_exposes_static_preview_render_and_quality_outputs(web_api):
    base_url, manager = web_api
    write_video_mvp_sample(manager.project_dir)
    video_dir = manager.project_dir / "video_mvp"
    (video_dir / "shot_previews").mkdir(parents=True, exist_ok=True)
    (video_dir / "shot_previews" / "shot_001_preview.png").write_bytes(b"png")
    (video_dir / "rendered_shots").mkdir(parents=True, exist_ok=True)
    (video_dir / "rendered_shots" / "shot_001.mp4").write_bytes(b"mp4")
    write_json(
        video_dir / "composition_plan.json",
        {
            "shot_id": "shot_001",
            "missing_assets": [],
            "subtitle": {"text": "A harbor opening."},
        },
    )
    write_json(
        video_dir / "shot_render_manifest.json",
        {"shot_id": "shot_001", "status": "rendered"},
    )
    write_json(
        video_dir / "shot_quality_report.json",
        {
            "shot_id": "shot_001",
            "status": "passed",
            "score": 95,
            "checks": [{"name": "preview_exists", "status": "passed", "message": "Preview image exists."}],
        },
    )

    state = request_json(base_url, "/api/video/state")

    assert state["shots"][0]["preview_image_exists"] is True
    assert state["shots"][0]["rendered_video_exists"] is True
    assert state["shots"][0]["review_status"] == "passed"
    assert state["summary"]["review_score"] == 95
    assert any(item["name"] == "shot_quality_report" and item["exists"] is True for item in state["artifacts"])


def test_video_media_serves_static_preview_with_query_token(web_api):
    base_url, manager = web_api
    preview = manager.project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.png"
    preview.parent.mkdir(parents=True, exist_ok=True)
    preview.write_bytes(b"png bytes")

    with urlopen(f"{base_url}/video-media?kind=preview&shot_id=shot_001&token={TEST_TOKEN}", timeout=15) as response:
        assert response.headers["Content-Type"] == "image/png"
        assert response.read() == b"png bytes"


def test_video_state_exposes_render_failure_and_ffmpeg_guidance(web_api):
    base_url, manager = web_api
    write_video_mvp_sample(manager.project_dir)
    write_json(
        manager.project_dir / "video_mvp" / "shot_render_manifest.json",
        {"shot_id": "shot_001", "status": "failed", "error": "FFmpeg was not found."},
    )

    state = request_json(base_url, "/api/video/state")

    assert state["summary"]["render_error"] == "FFmpeg was not found."
    assert state["shots"][0]["render_error"] == "FFmpeg was not found."
    assert "FFMPEG_BINARY" in VIDEO_HTML


def test_video_artifact_rejects_unknown_or_unsafe_name(web_api):
    base_url, _manager = web_api
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/video/artifact?name=../../secret")
    assert error.value.code == 400

    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/video/artifact?name=not_allowed")
    assert error.value.code == 400


def test_video_artifact_reads_allowed_json_file(web_api):
    base_url, manager = web_api
    write_video_mvp_sample(manager.project_dir)

    artifact = request_json(base_url, "/api/video/artifact?name=shot_table")

    assert artifact["name"] == "shot_table"
    assert artifact["path"] == "video_mvp/shot_table.json"
    assert artifact["truncated"] is False
    assert '"shot_id": "shot_001"' in artifact["content"]


def test_video_preview_rejects_invalid_shot_id(web_api):
    base_url, _manager = web_api
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/video/preview?shot_id=../secret")
    assert error.value.code == 400


def test_video_preview_reads_allowed_shot_preview(web_api):
    base_url, manager = web_api
    write_video_mvp_sample(manager.project_dir)
    preview_path = manager.project_dir / "video_mvp" / "shot_previews" / "shot_001_preview.json"
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    preview_path.write_text(
        json.dumps(
            {
                "mock_preview": True,
                "shot_id": "shot_001",
                "duration_sec": 4,
                "layers": [],
                "subtitle": "A test subtitle.",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    preview = request_json(base_url, "/api/video/preview?shot_id=shot_001")

    assert preview["shot_id"] == "shot_001"
    assert preview["path"] == "video_mvp/shot_previews/shot_001_preview.json"
    assert preview["preview"]["subtitle"] == "A test subtitle."


def test_video_run_mock_starts_video_command(web_api):
    base_url, _manager = web_api
    started = request_json(base_url, "/api/video/run", {"mode": "mock"})

    assert started["status"] == "running"
    assert started["action"] == "video_mvp"
    assert "main.py" in started["command"]
    assert "--video-mvp" in started["command"]
    assert "--mock" in started["command"]


def test_video_repeated_start_returns_409(web_api):
    base_url, manager = web_api
    manager.start_command(["-c", "import time; time.sleep(20)"], "long")
    time.sleep(0.3)
    with pytest.raises(HTTPError) as error:
        request_json(base_url, "/api/video/run", {"mode": "mock"})
    assert error.value.code == 409
    assert "已有任务正在运行" in error_json(error.value)["error"]
    manager.cancel_job()


def test_video_real_mode_starts_without_llm_settings(web_api):
    base_url, _manager = web_api
    started = request_json(base_url, "/api/video/run", {"mode": "real"})

    assert started["status"] == "running"
    assert started["action"] == "video_mvp"
    assert "--video-mvp" in started["command"]
    assert "--mock" not in started["command"]


def test_settings_get_does_not_return_full_key(web_api):
    base_url, manager = web_api
    fake_key = "test-secret-1234"
    os.environ["OPENAI_API_KEY"] = fake_key
    settings = request_json(base_url, "/api/settings")
    encoded = json.dumps(settings, ensure_ascii=False)
    assert fake_key not in encoded
    assert settings["api_key_masked"] == "tes...1234"
    assert settings["base_url"] == ""
    assert settings["api_mode"] == "auto"
    os.environ.pop("OPENAI_API_KEY", None)


def test_settings_api_key_can_persist_and_clear(web_api):
    base_url, manager = web_api
    fake_key = "test-secret-5678"
    result = request_json(
        base_url,
        "/api/settings/api-key",
        {
            "api_key": fake_key,
            "model": "relay-model",
            "base_url": "https://relay.example/v1",
            "api_mode": "chat_completions",
            "persist": True,
        },
    )
    assert result["ok"] is True
    assert result["api_key_masked"] == "tes...5678"
    assert result["model"] == "relay-model"
    assert result["base_url"] == "https://relay.example/v1"
    assert result["api_mode"] == "chat_completions"
    assert fake_key not in json.dumps(result, ensure_ascii=False)
    env_text = manager.env_path.read_text(encoding="utf-8")
    assert fake_key in env_text
    assert "OPENAI_MODEL=relay-model" in env_text
    assert "OPENAI_BASE_URL=https://relay.example/v1" in env_text
    assert "OPENAI_API_MODE=chat_completions" in env_text

    state = request_json(base_url, "/api/state")
    assert fake_key not in json.dumps(state, ensure_ascii=False)

    cleared = request_json(base_url, "/api/settings/clear-api-key", {})
    assert cleared["api_key_configured"] is False
    cleared_env = manager.env_path.read_text(encoding="utf-8")
    assert "OPENAI_API_KEY" not in cleared_env
    assert "OPENAI_MODEL" not in cleared_env
    assert "OPENAI_BASE_URL" not in cleared_env
    assert "OPENAI_API_MODE" not in cleared_env


def test_settings_can_update_relay_fields_without_resending_key(web_api):
    base_url, manager = web_api
    manager.env_path.write_text("OPENAI_API_KEY=test-secret-9999\n", encoding="utf-8")

    result = request_json(
        base_url,
        "/api/settings/api-key",
        {
            "api_key": "",
            "model": "relay-model-2",
            "base_url": "https://relay-two.example/v1",
            "api_mode": "chat_completions",
            "persist": True,
        },
    )

    assert result["ok"] is True
    env_text = manager.env_path.read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=test-secret-9999" in env_text
    assert "OPENAI_MODEL=relay-model-2" in env_text
    assert "OPENAI_BASE_URL=https://relay-two.example/v1" in env_text
