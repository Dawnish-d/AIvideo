import base64
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from config import ROOT_DIR

FAKE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADElEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=="
)


class FakeComfyUIHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send_bytes(b"ComfyUI", content_type="text/plain")
            return
        if parsed.path.startswith("/history/"):
            prompt_id = parsed.path.rsplit("/", 1)[-1]
            self._send_json(
                {
                    prompt_id: {
                        "status": {"status_str": "success", "completed": True},
                        "outputs": {
                            "7": {
                                "images": [
                                    {
                                        "filename": "fake_asset.png",
                                        "subfolder": "",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                    }
                }
            )
            return
        if parsed.path == "/view":
            self._send_bytes(FAKE_PNG, content_type="image/png")
            return
        self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/prompt":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        assert isinstance(payload.get("prompt"), dict)
        count = getattr(self.server, "prompt_count", 0) + 1
        setattr(self.server, "prompt_count", count)
        self._send_json({"prompt_id": f"fake_prompt_{count}"})

    def _send_json(self, data):
        body = json.dumps(data).encode("utf-8")
        self._send_bytes(body, content_type="application/json")

    def _send_bytes(self, data: bytes, content_type: str):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start_fake_comfyui():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeComfyUIHandler)
    server.prompt_count = 0
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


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


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def make_video_mvp_project(tmp_path: Path) -> Path:
    project_dir = tmp_path / "projects" / "novel_001"
    video_dir = project_dir / "video_mvp"
    created_at = "2026-07-10T00:00:00+00:00"
    assets = [
        {
            "asset_id": "character_001",
            "asset_type": "character",
            "name": "Main character",
            "description": "Character visual reference.",
            "priority": "high",
            "status": "pending",
            "file_path": "",
            "source": "test",
            "reusable": True,
            "created_at": created_at,
        },
        {
            "asset_id": "scene_001",
            "asset_type": "scene",
            "name": "Harbor scene",
            "description": "Wide cinematic harbor background.",
            "priority": "high",
            "status": "pending",
            "file_path": "",
            "source": "test",
            "reusable": True,
            "created_at": created_at,
        },
        {
            "asset_id": "prop_001",
            "asset_type": "prop",
            "name": "Map fragment",
            "description": "Readable prop concept.",
            "priority": "medium",
            "status": "pending",
            "file_path": "",
            "source": "test",
            "reusable": True,
            "created_at": created_at,
        },
        {
            "asset_id": "audio_001",
            "asset_type": "audio",
            "name": "Sea wind",
            "description": "Audio placeholder.",
            "priority": "low",
            "status": "pending",
            "file_path": "",
            "source": "test",
            "reusable": False,
            "created_at": created_at,
        },
    ]
    write_json(
        video_dir / "asset_registry.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": created_at,
            "source_file": "test",
            "asset_count": len(assets),
            "assets": assets,
        },
    )
    write_json(
        video_dir / "visual_prompts.json",
        {
            "project_id": "novel_001",
            "chapter_id": "chapter_001",
            "created_at": created_at,
            "source_files": ["test"],
            "character_prompts": [
                {
                    "prompt_id": "prompt_character_001",
                    "asset_id": "character_001",
                    "asset_type": "character",
                    "name": "Main character",
                    "chinese_description": "角色资产测试描述",
                    "english_prompt": "character design sheet, clean production art",
                    "source_shot_ids": ["shot_001"],
                }
            ],
            "scene_prompts": [
                {
                    "prompt_id": "prompt_scene_001",
                    "asset_id": "scene_001",
                    "asset_type": "scene",
                    "name": "Harbor scene",
                    "chinese_description": "场景资产测试描述",
                    "english_prompt": "cinematic harbor background, wide shot",
                    "source_shot_ids": ["shot_001"],
                }
            ],
            "prop_prompts": [
                {
                    "prompt_id": "prompt_prop_001",
                    "asset_id": "prop_001",
                    "asset_type": "prop",
                    "name": "Map fragment",
                    "chinese_description": "道具资产测试描述",
                    "english_prompt": "isolated map fragment prop concept art",
                    "source_shot_ids": ["shot_001"],
                }
            ],
            "prompt_count": 3,
        },
    )
    return project_dir


def test_generate_assets_mock_creates_files_and_updates_registry(tmp_path):
    project_dir = make_video_mvp_project(tmp_path)
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    run_main(["--generate-assets", "--mock"], env)

    generated_dir = project_dir / "video_mvp" / "generated_assets"
    assert generated_dir.exists()
    assert (generated_dir / "characters").exists()
    assert (generated_dir / "scenes").exists()
    assert (generated_dir / "props").exists()

    registry = load_json(project_dir / "video_mvp" / "asset_registry.json")
    assets_by_id = {asset["asset_id"]: asset for asset in registry["assets"]}

    for asset_id in ["character_001", "scene_001", "prop_001"]:
        asset = assets_by_id[asset_id]
        assert asset["status"] == "generated"
        assert asset["generation_backend"] == "mock"
        assert asset["generation_prompt"]
        generated_path = project_dir / asset["file_path"]
        assert generated_path.exists()
        assert generated_path.suffix in {".png", ".json"}

    assert assets_by_id["audio_001"]["status"] == "skipped"


def test_generate_assets_mock_can_run_twice(tmp_path):
    project_dir = make_video_mvp_project(tmp_path)
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    run_main(["--generate-assets", "--mock"], env)
    run_main(["--generate-assets", "--mock"], env)

    registry = load_json(project_dir / "video_mvp" / "asset_registry.json")
    statuses = {asset["asset_id"]: asset["status"] for asset in registry["assets"]}
    assert statuses["character_001"] == "generated"
    assert statuses["scene_001"] == "generated"
    assert statuses["prop_001"] == "generated"


def test_generate_assets_comfyui_success_with_fake_server(tmp_path):
    project_dir = make_video_mvp_project(tmp_path)
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env.pop("OPENAI_API_KEY", None)

    server = start_fake_comfyui()
    try:
        port = server.server_address[1]
        env["COMFYUI_BASE_URL"] = f"http://127.0.0.1:{port}"
        run_main(["--generate-assets", "--backend", "comfyui"], env)
    finally:
        server.shutdown()
        server.server_close()

    registry = load_json(project_dir / "video_mvp" / "asset_registry.json")
    assets_by_id = {asset["asset_id"]: asset for asset in registry["assets"]}
    for asset_id in ["character_001", "scene_001", "prop_001"]:
        asset = assets_by_id[asset_id]
        assert asset["status"] == "generated"
        assert asset["generation_backend"] == "comfyui"
        generated_path = project_dir / asset["file_path"]
        assert generated_path.exists()
        assert generated_path.read_bytes() == FAKE_PNG

    assert assets_by_id["audio_001"]["status"] == "skipped"
    assert server.prompt_count == 3


def test_generate_assets_comfyui_unavailable_marks_assets_failed(tmp_path):
    project_dir = make_video_mvp_project(tmp_path)
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env["COMFYUI_BASE_URL"] = "http://127.0.0.1:9"
    env.pop("OPENAI_API_KEY", None)

    completed = run_main(["--generate-assets", "--backend", "comfyui"], env, expected_returncode=1)
    assert "python main.py --check-comfyui" in completed.stdout

    registry = load_json(project_dir / "video_mvp" / "asset_registry.json")
    assets_by_id = {asset["asset_id"]: asset for asset in registry["assets"]}
    for asset_id in ["character_001", "scene_001", "prop_001"]:
        asset = assets_by_id[asset_id]
        assert asset["status"] == "failed"
        assert asset["generation_backend"] == "comfyui"
        assert "python main.py --check-comfyui" in asset["error_message"]

    assert assets_by_id["audio_001"]["status"] == "skipped"


def test_check_comfyui_returns_clear_error_when_unavailable(tmp_path):
    env = os.environ.copy()
    env["AI_NOVEL_PROJECTS_DIR"] = str(tmp_path / "projects")
    env["COMFYUI_BASE_URL"] = "http://127.0.0.1:9"
    env.pop("OPENAI_API_KEY", None)

    completed = run_main(["--check-comfyui"], env, expected_returncode=1)
    result = json.loads(completed.stdout)
    assert result["base_url"] == "http://127.0.0.1:9"
    assert result["ok"] is False
    assert result["status"] == "connection_error"
    assert "Cannot connect to ComfyUI" in result["error_message"]
