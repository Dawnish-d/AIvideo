from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from config import AGENT_STAGE_IDS, ALL_STAGE_IDS, API_MODES, DEFAULT_MODEL, INPUT_PATH, PROJECT_DIR, REQUIRED_INPUT_FIELDS, ROOT_DIR
from storage.env_store import load_env_values, mask_api_key, write_env_values
from storage.file_store import ensure_parent, read_json, write_json


ALLOWED_WEB_HOSTS = {"127.0.0.1", "localhost"}
TOKEN_HEADER = "X-AI-Novel-Token"
MAX_BODY_BYTES = 256 * 1024
MAX_ARTIFACT_BYTES = 1 * 1024 * 1024
LOCAL_ONLY_ERROR = "第一阶段 Web 控制台只允许本机访问，请使用 127.0.0.1 或 localhost。"

ARTIFACTS: dict[str, dict[str, str]] = {
    "project_config": {"label": "项目配置", "path": "project_config.json", "kind": "json"},
    "manifest": {"label": "运行清单", "path": "run_manifest.json", "kind": "json"},
    "story_bible": {"label": "故事圣经", "path": "story_bible.json", "kind": "json"},
    "character": {"label": "人物卡", "path": "characters/character_001.json", "kind": "json"},
    "outline": {"label": "第一章大纲", "path": "outlines/chapter_001_outline.json", "kind": "json"},
    "draft": {"label": "草稿", "path": "chapters/chapter_001/draft_v1.md", "kind": "markdown"},
    "review": {"label": "审稿报告", "path": "chapters/chapter_001/review_v1.json", "kind": "json"},
    "final": {"label": "终稿", "path": "chapters/chapter_001/final.md", "kind": "markdown"},
    "adaptation_scene": {"label": "改编场景", "path": "chapters/chapter_001/adaptation_scene.json", "kind": "json"},
    "asset_requirements": {"label": "资产需求", "path": "adaptation/asset_requirements.json", "kind": "json"},
    "diagnostic": {"label": "诊断报告", "path": "debug/diagnostic_report.md", "kind": "markdown"},
    "generation_log": {"label": "生成日志", "path": "logs/generation_log.jsonl", "kind": "jsonl"},
    "prompt_history": {"label": "Prompt 历史", "path": "logs/prompt_history.jsonl", "kind": "jsonl"},
    "llm_raw_responses": {"label": "LLM 原始响应", "path": "logs/llm_raw_responses.jsonl", "kind": "jsonl"},
    "validation_log": {"label": "校验日志", "path": "logs/validation_log.jsonl", "kind": "jsonl"},
    "error_report": {"label": "错误报告", "path": "logs/error_report.md", "kind": "markdown"},
}

VIDEO_ARTIFACTS: dict[str, dict[str, str]] = {
    "video_manifest": {"label": "视频运行清单", "path": "video_mvp/video_mvp_manifest.json", "kind": "json"},
    "shot_table": {"label": "镜头表", "path": "video_mvp/shot_table.json", "kind": "json"},
    "asset_registry": {"label": "资产库", "path": "video_mvp/asset_registry.json", "kind": "json"},
    "visual_prompts": {"label": "视觉提示词", "path": "video_mvp/visual_prompts.json", "kind": "json"},
    "composition_plan": {"label": "静态合成方案", "path": "video_mvp/composition_plan.json", "kind": "json"},
    "shot_render_manifest": {"label": "镜头渲染清单", "path": "video_mvp/shot_render_manifest.json", "kind": "json"},
    "shot_quality_report": {"label": "镜头质检报告", "path": "video_mvp/shot_quality_report.json", "kind": "json"},
    "video_log": {"label": "视频生成日志", "path": "video_mvp/logs/video_mvp_generation_log.jsonl", "kind": "jsonl"},
}

SHOT_ID_PATTERN = re.compile(r"^shot_\d{3,}$")

DEFAULT_INPUT = {
    "mode": "user_guided",
    "genre": "校园悬疑",
    "basic_idea": "男主在宿舍桌前发现一张奇怪纸条，纸条提醒他今晚不要回头。",
    "main_character": "普通男大学生",
    "style": "紧张、悬疑、画面感强",
    "target_reader": "喜欢校园悬疑和反转短篇的年轻读者",
    "adaptation_priority": True,
    "chapter_count": 1,
    "forbidden_elements": [
        "不要出现过度血腥描写",
        "不要直接模仿具体已出版作品",
        "不要使用真实学校名称",
    ],
}


def validate_web_host(host: str) -> str:
    normalized = str(host or "").strip().lower()
    if normalized not in ALLOWED_WEB_HOSTS:
        raise ValueError(LOCAL_ONLY_ERROR)
    return normalized


class JobManager:
    def __init__(
        self,
        root_dir: str | Path = ROOT_DIR,
        input_path: str | Path = INPUT_PATH,
        project_dir: str | Path = PROJECT_DIR,
        env_path: str | Path | None = None,
        access_token: str | None = None,
    ) -> None:
        self.root_dir = Path(root_dir)
        self.input_path = Path(input_path)
        self.project_dir = Path(project_dir)
        self.env_path = Path(env_path) if env_path is not None else self.root_dir / ".env"
        self.access_token = access_token or secrets.token_urlsafe(24)
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._job: dict[str, Any] = self._idle_job()

    def _idle_job(self) -> dict[str, Any]:
        return {
            "job_id": "",
            "status": "idle",
            "action": None,
            "started_at": None,
            "finished_at": None,
            "returncode": None,
            "output": "",
            "command": [],
            "error": None,
            "can_cancel": False,
        }

    def read_input(self) -> dict[str, Any]:
        if not self.input_path.exists():
            return dict(DEFAULT_INPUT)
        data = read_json(self.input_path)
        return {**DEFAULT_INPUT, **data}

    def save_input(self, data: dict[str, Any]) -> dict[str, Any]:
        normalized = {
            "mode": "user_guided",
            "genre": str(data.get("genre", "")).strip(),
            "basic_idea": str(data.get("basic_idea", "")).strip(),
            "main_character": str(data.get("main_character", "")).strip(),
            "style": str(data.get("style", "")).strip(),
            "target_reader": str(data.get("target_reader", "")).strip(),
            "adaptation_priority": bool(data.get("adaptation_priority", True)),
            "chapter_count": max(1, int(data.get("chapter_count") or 1)),
            "forbidden_elements": _normalize_forbidden(data.get("forbidden_elements", [])),
        }
        missing = [field for field in REQUIRED_INPUT_FIELDS if field not in normalized or normalized[field] in ("", [])]
        if missing:
            raise ValueError(f"缺少必要字段：{', '.join(missing)}")
        ensure_parent(self.input_path)
        write_json(self.input_path, normalized)
        return normalized

    def settings_status(self) -> dict[str, Any]:
        env_values = load_env_values(self.env_path)
        api_key = os.environ.get("OPENAI_API_KEY") or env_values.get("OPENAI_API_KEY", "")
        model = os.environ.get("OPENAI_MODEL") or env_values.get("OPENAI_MODEL") or DEFAULT_MODEL
        base_url = os.environ.get("OPENAI_BASE_URL") or env_values.get("OPENAI_BASE_URL", "")
        api_mode = os.environ.get("OPENAI_API_MODE") or env_values.get("OPENAI_API_MODE") or "auto"
        api_mode = str(api_mode).strip().lower() or "auto"
        if api_mode not in API_MODES:
            api_mode = "auto"
        return {
            "api_key_configured": bool(api_key),
            "api_key_masked": mask_api_key(api_key),
            "model": model,
            "base_url": base_url,
            "api_mode": api_mode,
            "env_file_exists": self.env_path.exists(),
        }

    def set_api_key(self, payload: dict[str, Any]) -> dict[str, Any]:
        env_values = load_env_values(self.env_path)
        existing_api_key = os.environ.get("OPENAI_API_KEY") or env_values.get("OPENAI_API_KEY", "")
        api_key = str(payload.get("api_key") or "").strip()
        model = str(payload.get("model") or "").strip()
        base_url = str(payload.get("base_url") or "").strip()
        api_mode = str(payload.get("api_mode") or "auto").strip().lower() or "auto"
        persist = bool(payload.get("persist", False))
        if not api_key and not existing_api_key:
            raise ValueError("API Key 不能为空。")
        if "\n" in api_key or "\r" in api_key:
            raise ValueError("API Key 格式不合法。")
        if model and ("\n" in model or "\r" in model):
            raise ValueError("模型名格式不合法。")
        if base_url and ("\n" in base_url or "\r" in base_url):
            raise ValueError("Base URL 格式不合法。")
        if api_mode not in API_MODES:
            allowed = ", ".join(sorted(API_MODES))
            raise ValueError(f"OPENAI_API_MODE 只能是：{allowed}。")

        if api_key:
            os.environ["OPENAI_API_KEY"] = api_key
        if model:
            os.environ["OPENAI_MODEL"] = model
        if base_url:
            os.environ["OPENAI_BASE_URL"] = base_url
        else:
            os.environ.pop("OPENAI_BASE_URL", None)
        os.environ["OPENAI_API_MODE"] = api_mode
        if persist:
            updates: dict[str, str | None] = {}
            if api_key:
                updates["OPENAI_API_KEY"] = api_key
            updates["OPENAI_MODEL"] = model or DEFAULT_MODEL
            updates["OPENAI_BASE_URL"] = base_url or None
            updates["OPENAI_API_MODE"] = api_mode
            write_env_values(self.env_path, updates)

        status = self.settings_status()
        return {"ok": True, **status, "persisted": persist}

    def clear_api_key(self) -> dict[str, Any]:
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("OPENAI_MODEL", None)
        os.environ.pop("OPENAI_BASE_URL", None)
        os.environ.pop("OPENAI_API_MODE", None)
        if self.env_path.exists():
            write_env_values(
                self.env_path,
                {
                    "OPENAI_API_KEY": None,
                    "OPENAI_MODEL": None,
                    "OPENAI_BASE_URL": None,
                    "OPENAI_API_MODE": None,
                },
            )
        status = self.settings_status()
        return {"ok": True, **status}

    def project_state(self) -> dict[str, Any]:
        manifest_path = self.project_dir / "run_manifest.json"
        manifest = read_json(manifest_path) if manifest_path.exists() else None
        artifacts = []
        for name, item in ARTIFACTS.items():
            path = self.project_dir / item["path"]
            artifacts.append(
                {
                    "name": name,
                    "label": item["label"],
                    "kind": item["kind"],
                    "path": item["path"],
                    "exists": path.exists(),
                    "size": path.stat().st_size if path.exists() else 0,
                }
            )
        settings = self.settings_status()
        return {
            "input": self.read_input(),
            "input_path": str(self.input_path),
            "project_dir": str(self.project_dir),
            "manifest": manifest,
            "artifacts": artifacts,
            "stage_ids": AGENT_STAGE_IDS,
            "all_stage_ids": ALL_STAGE_IDS,
            "openai_key_configured": settings["api_key_configured"],
            "api_key_masked": settings["api_key_masked"],
            "model": settings["model"],
            "settings": settings,
            "job": self.job_status(),
        }

    def job_status(self) -> dict[str, Any]:
        with self._lock:
            job = dict(self._job)
            job["can_cancel"] = job.get("status") == "running"
            return job

    def start_command(self, args: list[str], action: str) -> dict[str, Any]:
        with self._lock:
            if self._job.get("status") == "running":
                raise RuntimeError("已有任务正在运行，请等待完成或取消当前任务。")
            job_id = f"job_{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(3)}"
            self._job = {
                "job_id": job_id,
                "status": "running",
                "action": action,
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": None,
                "returncode": None,
                "output": "",
                "command": [sys.executable, *args],
                "error": None,
                "can_cancel": True,
            }
            self._process = None
        thread = threading.Thread(target=self._run_subprocess, args=(args,), daemon=True)
        thread.start()
        return self.job_status()

    def cancel_job(self) -> dict[str, Any]:
        with self._lock:
            if self._job.get("status") != "running":
                raise ValueError("当前没有正在运行的任务。")
            process = self._process
            self._job["status"] = "cancelled"
            self._job["can_cancel"] = False
            self._job["error"] = "任务已取消。"
            self._job["output"] = (self._job.get("output") or "") + "\n任务已取消。\n"

        deadline = time.time() + 1
        while process is None and time.time() < deadline:
            time.sleep(0.05)
            with self._lock:
                process = self._process

        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

        with self._lock:
            self._job["finished_at"] = self._job.get("finished_at") or time.strftime("%Y-%m-%d %H:%M:%S")
            self._job["returncode"] = process.returncode if process is not None else None
            self._process = None
        return self.job_status()

    def _run_subprocess(self, args: list[str]) -> None:
        env = os.environ.copy()
        env["AI_NOVEL_INPUT_PATH"] = str(self.input_path)
        env["AI_NOVEL_PROJECTS_DIR"] = str(self.project_dir.parent)
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            process = subprocess.Popen(
                [sys.executable, *args],
                cwd=self.root_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            with self._lock:
                self._process = process
            output_parts: list[str] = []
            assert process.stdout is not None
            for line in process.stdout:
                output_parts.append(line)
                with self._lock:
                    if self._job.get("status") == "cancelled":
                        continue
                    self._job["output"] = "".join(output_parts)
            returncode = process.wait()
            with self._lock:
                if self._job.get("status") == "cancelled":
                    self._job["returncode"] = returncode
                    self._job["finished_at"] = self._job.get("finished_at") or time.strftime("%Y-%m-%d %H:%M:%S")
                    self._process = None
                    return
                self._job["status"] = "completed" if returncode == 0 else "failed"
                self._job["can_cancel"] = False
                self._job["returncode"] = returncode
                self._job["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                self._job["output"] = "".join(output_parts)
                self._process = None
        except Exception as exc:
            with self._lock:
                if self._job.get("status") != "cancelled":
                    self._job["status"] = "failed"
                    self._job["can_cancel"] = False
                    self._job["returncode"] = -1
                    self._job["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    self._job["error"] = f"{type(exc).__name__}: {exc}"
                self._process = None

    def build_run_args(self, payload: dict[str, Any]) -> list[str]:
        mode = payload.get("mode", "mock")
        if mode not in {"mock", "real"}:
            raise ValueError("mode 只能是 mock 或 real。")
        if mode == "real" and not self.settings_status()["api_key_configured"]:
            raise ValueError("未检测到 OPENAI_API_KEY，不能运行真实 LLM 模式。")
        args = ["main.py"]
        if mode == "mock":
            args.append("--mock")
        if payload.get("debug"):
            args.append("--debug")
        stop_after = str(payload.get("stop_after") or "").strip()
        if stop_after:
            if stop_after not in ALL_STAGE_IDS:
                raise ValueError("非法 stop-after 阶段。")
            args.extend(["--stop-after", stop_after])
        resume_from = str(payload.get("resume_from") or "").strip()
        if resume_from:
            if resume_from not in AGENT_STAGE_IDS:
                raise ValueError("非法 resume-from 阶段。")
            args.extend(["--resume-from", resume_from])
        return args

    def build_video_run_args(self, payload: dict[str, Any]) -> list[str]:
        mode = payload.get("mode", "mock")
        if mode not in {"mock", "real"}:
            raise ValueError("mode 只能是 mock 或 real。")
        args = ["main.py", "--video-mvp"]
        if mode == "mock":
            args.append("--mock")
        return args

    def _missing_video_llm_config(self) -> list[str]:
        env_values = load_env_values(self.env_path)
        values = {
            "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY") or env_values.get("OPENAI_API_KEY", ""),
            "OPENAI_BASE_URL": os.environ.get("OPENAI_BASE_URL") or env_values.get("OPENAI_BASE_URL", ""),
            "OPENAI_MODEL": os.environ.get("OPENAI_MODEL") or env_values.get("OPENAI_MODEL", ""),
        }
        return [name for name, value in values.items() if not str(value or "").strip()]

    def video_state(self) -> dict[str, Any]:
        video_dir = self.project_dir / "video_mvp"
        manifest, manifest_error = self._read_optional_json(video_dir / "video_mvp_manifest.json")
        shot_table, shot_error = self._read_optional_json(video_dir / "shot_table.json")
        asset_registry, registry_error = self._read_optional_json(video_dir / "asset_registry.json")
        visual_prompts, prompts_error = self._read_optional_json(video_dir / "visual_prompts.json")
        composition, composition_error = self._read_optional_json(video_dir / "composition_plan.json")
        render_manifest, render_error = self._read_optional_json(video_dir / "shot_render_manifest.json")
        quality_report, quality_error = self._read_optional_json(video_dir / "shot_quality_report.json")

        shots_data = shot_table.get("shots", []) if isinstance(shot_table, dict) else []
        assets = asset_registry.get("assets", []) if isinstance(asset_registry, dict) else []
        prompt_count = visual_prompts.get("prompt_count", 0) if isinstance(visual_prompts, dict) else 0

        shots = []
        for shot in shots_data:
            if not isinstance(shot, dict):
                continue
            shot_id = str(shot.get("shot_id") or "")
            composition_for_shot = composition if isinstance(composition, dict) and composition.get("shot_id") == shot_id else {}
            render_for_shot = render_manifest if isinstance(render_manifest, dict) and render_manifest.get("shot_id") == shot_id else {}
            review_for_shot = quality_report if isinstance(quality_report, dict) and quality_report.get("shot_id") == shot_id else {}
            preview_image_path = video_dir / "shot_previews" / f"{shot_id}_preview.png"
            preview_json_path = video_dir / "shot_previews" / f"{shot_id}_preview.json"
            rendered_video_path = video_dir / "rendered_shots" / f"{shot_id}.mp4"
            shots.append(
                {
                    "shot_id": shot_id,
                    "duration_sec": shot.get("duration_sec"),
                    "visual_goal": shot.get("action", ""),
                    "location": shot.get("location", ""),
                    "mood": shot.get("emotion", ""),
                    "camera_movement": shot.get("camera", ""),
                    "required_asset_count": len(shot.get("required_assets", [])),
                    "layer_count": len(composition_for_shot.get("layers", [])),
                    "review_status": review_for_shot.get("status", ""),
                    "review_score": review_for_shot.get("score"),
                    "preview_exists": preview_json_path.exists() or preview_image_path.exists(),
                    "preview_image_exists": preview_image_path.exists(),
                    "preview_image_path": f"video_mvp/shot_previews/{shot_id}_preview.png",
                    "rendered_video_exists": rendered_video_path.exists(),
                    "rendered_video_path": f"video_mvp/rendered_shots/{shot_id}.mp4",
                    "render_status": render_for_shot.get("status", ""),
                    "render_error": str(render_for_shot.get("error") or ""),
                }
            )

        generated_asset_count = sum(
            1 for item in assets if isinstance(item, dict) and item.get("status") == "generated"
        )
        pending_asset_count = sum(
            1 for item in assets if isinstance(item, dict) and item.get("status") == "pending"
        )
        status = manifest.get("status") if isinstance(manifest, dict) else None
        summary = {
            "status": status or ("generated" if video_dir.exists() else "not_generated"),
            "shot_count": len(shots),
            "asset_count": len(assets),
            "generated_asset_count": generated_asset_count,
            "pending_asset_count": pending_asset_count,
            "missing_asset_count": pending_asset_count,
            "prompt_count": prompt_count,
            "review_status": quality_report.get("status") if isinstance(quality_report, dict) else None,
            "review_score": quality_report.get("score") if isinstance(quality_report, dict) else None,
            "render_error": str(render_manifest.get("error") or "") if isinstance(render_manifest, dict) else "",
            "final_status": None,
            "total_duration_sec": (
                sum(int(shot.get("duration_sec") or 0) for shot in shots_data if isinstance(shot, dict))
            ),
        }
        warnings = [
            error
            for error in [
                manifest_error,
                shot_error,
                registry_error,
                prompts_error,
                composition_error,
                render_error,
                quality_error,
            ]
            if error
        ]
        return {
            "project_dir": str(self.project_dir),
            "video_dir": str(video_dir),
            "exists": video_dir.exists(),
            "manifest": manifest,
            "summary": summary,
            "shots": shots,
            "quality_report": quality_report if isinstance(quality_report, dict) else {},
            "artifacts": self._video_artifact_metadata(),
            "warnings": warnings,
            "settings": self.settings_status(),
            "job": self.job_status(),
        }

    def _read_optional_json(self, path: Path) -> tuple[Any | None, str | None]:
        if not path.exists():
            return None, None
        try:
            return read_json(path), None
        except Exception as exc:
            return None, f"{path.name}: {type(exc).__name__}: {exc}"

    def _video_artifact_metadata(self) -> list[dict[str, Any]]:
        artifacts = []
        for name, item in VIDEO_ARTIFACTS.items():
            path = self.project_dir / item["path"]
            artifacts.append(
                {
                    "name": name,
                    "label": item["label"],
                    "kind": item["kind"],
                    "path": item["path"],
                    "exists": path.exists(),
                    "size": path.stat().st_size if path.exists() else 0,
                }
            )
        return artifacts

    def read_artifact(self, name: str) -> dict[str, Any]:
        return self._read_catalog_artifact(name, ARTIFACTS)

    def read_video_artifact(self, name: str) -> dict[str, Any]:
        return self._read_catalog_artifact(name, VIDEO_ARTIFACTS)

    def _read_catalog_artifact(self, name: str, catalog: dict[str, dict[str, str]]) -> dict[str, Any]:
        if name not in catalog:
            raise KeyError("不允许读取该文件。")
        item = catalog[name]
        path = (self.project_dir / item["path"]).resolve()
        project_root = self.project_dir.resolve()
        if project_root not in path.parents and path != project_root:
            raise KeyError("非法文件路径。")
        if not path.exists():
            raise FileNotFoundError(item["path"])

        size = path.stat().st_size
        truncated = size > MAX_ARTIFACT_BYTES
        with path.open("rb") as handle:
            raw = handle.read(MAX_ARTIFACT_BYTES if truncated else size)
        content = raw.decode("utf-8", errors="replace")
        warning = "文件较大，仅显示前 1MB。" if truncated else None

        if item["kind"] == "json" and not truncated:
            try:
                content = json.dumps(json.loads(content), ensure_ascii=False, indent=2)
            except json.JSONDecodeError:
                warning = "该文件不是合法 JSON，已按纯文本显示。"

        return {
            "name": name,
            "label": item["label"],
            "kind": item["kind"],
            "path": item["path"],
            "content": content,
            "truncated": truncated,
            "warning": warning,
        }

    def read_video_preview(self, shot_id: str) -> dict[str, Any]:
        if not SHOT_ID_PATTERN.fullmatch(shot_id or ""):
            raise ValueError("非法 shot_id。")
        preview_root = (self.project_dir / "video_mvp" / "shot_previews").resolve()
        path = (preview_root / f"{shot_id}_preview.json").resolve()
        if preview_root not in path.parents:
            raise ValueError("非法预览文件路径。")
        if not path.exists():
            raise FileNotFoundError(f"video_mvp/shot_previews/{shot_id}_preview.json")
        return {
            "shot_id": shot_id,
            "path": f"video_mvp/shot_previews/{shot_id}_preview.json",
            "preview": read_json(path),
        }

    def video_media_path(self, kind: str, shot_id: str) -> tuple[Path, str]:
        if kind not in {"preview", "rendered"} or not SHOT_ID_PATTERN.fullmatch(shot_id or ""):
            raise ValueError("非法视频媒体路径。")
        filename = f"{shot_id}_preview.png" if kind == "preview" else f"{shot_id}.mp4"
        folder = "shot_previews" if kind == "preview" else "rendered_shots"
        root = (self.project_dir / "video_mvp" / folder).resolve()
        path = (root / filename).resolve()
        if root not in path.parents or not path.is_file():
            raise FileNotFoundError(f"video_mvp/{folder}/{filename}")
        return path, "image/png" if kind == "preview" else "video/mp4"


def _normalize_forbidden(value: Any) -> list[str]:
    if isinstance(value, str):
        raw = value.replace("；", ";").replace("\n", ";").split(";")
    elif isinstance(value, list):
        raw = value
    else:
        raw = []
    return [str(item).strip() for item in raw if str(item).strip()]


def create_handler(job_manager: JobManager) -> type[BaseHTTPRequestHandler]:
    class WebConsoleHandler(BaseHTTPRequestHandler):
        server_version = "AINovelConsole/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                params = parse_qs(parsed.query)
                token = params.get("token", [""])[0]
                if token and secrets.compare_digest(token, job_manager.access_token):
                    self._send_html(INDEX_HTML)
                else:
                    self._send_html(TOKEN_REQUIRED_HTML)
                return
            if parsed.path == "/settings":
                params = parse_qs(parsed.query)
                token = params.get("token", [""])[0]
                if token and secrets.compare_digest(token, job_manager.access_token):
                    self._send_html(SETTINGS_HTML)
                else:
                    self._send_html(TOKEN_REQUIRED_HTML)
                return
            if parsed.path == "/video":
                params = parse_qs(parsed.query)
                token = params.get("token", [""])[0]
                if token and secrets.compare_digest(token, job_manager.access_token):
                    self._send_html(VIDEO_HTML)
                else:
                    self._send_html(TOKEN_REQUIRED_HTML)
                return
            if parsed.path == "/video-media":
                params = parse_qs(parsed.query)
                token = params.get("token", [""])[0]
                if not token or not secrets.compare_digest(token, job_manager.access_token):
                    self._send_json({"error": "token 无效或缺失，请从启动终端中的 URL 打开控制台。"}, HTTPStatus.FORBIDDEN)
                    return
                try:
                    path, content_type = job_manager.video_media_path(
                        params.get("kind", [""])[0],
                        params.get("shot_id", [""])[0],
                    )
                    self._send_binary(path.read_bytes(), content_type)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                except FileNotFoundError as exc:
                    self._send_json({"error": f"媒体尚未生成：{exc}"}, HTTPStatus.NOT_FOUND)
                return
            if parsed.path.startswith("/api/") and not self._check_token():
                return
            if parsed.path == "/api/state":
                self._send_json(job_manager.project_state())
                return
            if parsed.path == "/api/job":
                self._send_json(job_manager.job_status())
                return
            if parsed.path == "/api/settings":
                self._send_json(job_manager.settings_status())
                return
            if parsed.path == "/api/video/state":
                self._send_json(job_manager.video_state())
                return
            if parsed.path == "/api/video/artifact":
                params = parse_qs(parsed.query)
                name = params.get("name", [""])[0]
                try:
                    self._send_json(job_manager.read_video_artifact(name))
                except KeyError as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                except FileNotFoundError as exc:
                    self._send_json({"error": f"文件尚未生成：{exc}"}, HTTPStatus.NOT_FOUND)
                return
            if parsed.path == "/api/video/preview":
                params = parse_qs(parsed.query)
                shot_id = params.get("shot_id", [""])[0]
                try:
                    self._send_json(job_manager.read_video_preview(shot_id))
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                except FileNotFoundError as exc:
                    self._send_json({"error": f"预览尚未生成：{exc}"}, HTTPStatus.NOT_FOUND)
                return
            if parsed.path == "/api/artifact":
                params = parse_qs(parsed.query)
                name = params.get("name", [""])[0]
                try:
                    self._send_json(job_manager.read_artifact(name))
                except KeyError as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                except FileNotFoundError as exc:
                    self._send_json({"error": f"文件尚未生成：{exc}"}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/") and not self._check_token():
                return
            try:
                payload = self._read_json_body()
                if parsed.path == "/api/input":
                    saved = job_manager.save_input(payload)
                    self._send_json({"ok": True, "input": saved})
                    return
                if parsed.path == "/api/run":
                    args = job_manager.build_run_args(payload)
                    self._send_json(job_manager.start_command(args, "run"), HTTPStatus.ACCEPTED)
                    return
                if parsed.path == "/api/video/run":
                    args = job_manager.build_video_run_args(payload)
                    self._send_json(job_manager.start_command(args, "video_mvp"), HTTPStatus.ACCEPTED)
                    return
                if parsed.path == "/api/validate":
                    self._send_json(job_manager.start_command(["main.py", "--validate-only"], "validate"), HTTPStatus.ACCEPTED)
                    return
                if parsed.path == "/api/diagnose":
                    self._send_json(job_manager.start_command(["main.py", "--diagnose"], "diagnose"), HTTPStatus.ACCEPTED)
                    return
                if parsed.path == "/api/cancel":
                    self._send_json(job_manager.cancel_job())
                    return
                if parsed.path == "/api/settings/api-key":
                    self._send_json(job_manager.set_api_key(payload))
                    return
                if parsed.path == "/api/settings/clear-api-key":
                    self._send_json(job_manager.clear_api_key())
                    return
                if parsed.path == "/api/settings/test-api-key":
                    self._send_json({"error": "第一阶段暂未实现 API Key 可用性测试。"}, HTTPStatus.NOT_IMPLEMENTED)
                    return
                self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.CONFLICT)
            except Exception:
                self._send_json({"error": "服务器内部错误。"}, HTTPStatus.INTERNAL_SERVER_ERROR)

        def _check_token(self) -> bool:
            token = self.headers.get(TOKEN_HEADER, "")
            if secrets.compare_digest(token, job_manager.access_token):
                return True
            self._send_json({"error": "token 无效或缺失，请从启动终端中的 URL 打开控制台。"}, HTTPStatus.FORBIDDEN)
            return False

        def _read_json_body(self) -> dict[str, Any]:
            length_text = self.headers.get("Content-Length", "0")
            try:
                length = int(length_text)
            except ValueError as exc:
                raise ValueError("Content-Length 无效。") from exc
            if length > MAX_BODY_BYTES:
                if length <= MAX_BODY_BYTES * 4:
                    self.rfile.read(length)
                raise ValueError("请求体过大，最大允许 256KB。")
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError("JSON 解析失败。") from exc
            if not isinstance(data, dict):
                raise ValueError("请求体必须是 JSON object。")
            return data

        def _send_json(self, data: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(status)
            self._send_common_headers("application/json; charset=utf-8", len(body), html=False)
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html: str, status: HTTPStatus = HTTPStatus.OK) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self._send_common_headers("text/html; charset=utf-8", len(body), html=True)
            self.end_headers()
            self.wfile.write(body)

        def _send_binary(self, body: bytes, content_type: str) -> None:
            self.send_response(HTTPStatus.OK)
            self._send_common_headers(content_type, len(body), html=False)
            self.end_headers()
            self.wfile.write(body)

        def _send_common_headers(self, content_type: str, content_length: int, html: bool) -> None:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(content_length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            if html:
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                    "connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'",
                )

    return WebConsoleHandler


def create_server(host: str = "127.0.0.1", port: int = 8765, job_manager: JobManager | None = None) -> ThreadingHTTPServer:
    manager = job_manager or JobManager()
    return ThreadingHTTPServer((validate_web_host(host), port), create_handler(manager))


def run_web_console(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    host = validate_web_host(host)
    manager = JobManager()
    last_error: OSError | None = None
    for candidate in range(port, port + 20):
        try:
            server = create_server(host, candidate, manager)
            break
        except OSError as exc:
            last_error = exc
    else:
        raise RuntimeError(f"无法启动本地服务：{last_error}")

    actual_host, actual_port = server.server_address
    display_host = "127.0.0.1" if actual_host in {"0.0.0.0", "::"} else actual_host
    url = f"http://{display_host}:{actual_port}/?token={manager.access_token}"
    print("AI 小说 IP 孵化控制台已启动：", flush=True)
    print(url, flush=True)
    print("按 Ctrl+C 停止本地服务。", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n本地控制台已停止。")
    finally:
        server.server_close()


TOKEN_REQUIRED_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>缺少 token</title>
  <style>
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; font-family: "Microsoft YaHei", "Segoe UI", Arial, sans-serif; background: #eef2f1; color: #16201f; }
    main { max-width: 560px; background: #fff; border: 1px solid #dbe4e2; border-radius: 8px; padding: 28px; box-shadow: 0 14px 34px rgba(24, 35, 34, .08); }
    h1 { margin: 0 0 12px; font-size: 22px; }
    p { line-height: 1.7; color: #667371; }
    code { color: #16201f; }
  </style>
</head>
<body>
  <main>
    <h1>缺少 token</h1>
    <p>请从启动终端中的完整 URL 打开控制台，地址格式类似：</p>
    <p><code>http://127.0.0.1:8765/?token=xxxxxxxx</code></p>
  </main>
</body>
</html>
"""


SETTINGS_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>APP 设置</title>
  <style>
    :root {
      --bg: #eef3f1;
      --surface: #ffffff;
      --surface-2: #f6faf8;
      --text: #1f2b2a;
      --muted: #5f6e6b;
      --border: #d5dfdc;
      --accent: #188b72;
      --accent-dark: #126b58;
      --danger: #a43b35;
      --danger-bg: #ffe5e3;
      --radius: 8px;
      --shadow: 0 8px 28px rgba(24, 40, 36, .08);
    }
    * { box-sizing: border-box; }
    body { margin: 0; min-height: 100vh; background: var(--bg); color: var(--text); font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif; }
    .page { min-height: 100vh; display: grid; grid-template-columns: 236px minmax(0, 1fr); }
    aside { background: #1f302d; color: #e9f0ee; padding: 22px 16px; display: flex; flex-direction: column; gap: 22px; }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 17px; line-height: 1.3; }
    .mark { width: 34px; height: 34px; border-radius: var(--radius); background: #2fc19d; color: #08231f; display: grid; place-items: center; font-weight: 900; }
    nav { display: grid; gap: 6px; }
    nav button { border: 0; width: 100%; text-align: left; padding: 11px 12px; border-radius: var(--radius); background: transparent; color: #b9c8c5; font-size: 14px; cursor: pointer; }
    nav button.active, nav button:hover { background: #2b423e; color: #fff; }
    .side-note { margin-top: auto; font-size: 12px; line-height: 1.6; color: #a9bbb7; border-top: 1px solid #30413e; padding-top: 16px; }
    main { padding: 22px; display: grid; gap: 18px; align-content: start; }
    header, section { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow); }
    header { padding: 16px 18px; display: flex; align-items: center; justify-content: space-between; gap: 16px; }
    h1 { margin: 0; font-size: 22px; letter-spacing: 0; }
    h2 { margin: 0 0 14px; font-size: 17px; }
    .header-sub, .hint { color: var(--muted); font-size: 13px; line-height: 1.5; }
    .chips { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }
    .chip { border: 1px solid var(--border); background: var(--surface-2); border-radius: 999px; padding: 6px 10px; font-size: 12px; color: var(--muted); }
    .chip.ok { color: var(--accent-dark); border-color: #b9ded5; background: #edf8f5; }
    section { padding: 18px; max-width: 880px; }
    .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 14px; }
    label { display: grid; gap: 7px; color: #33413f; font-size: 13px; font-weight: 650; }
    input, select { width: 100%; border: 1px solid var(--border); border-radius: var(--radius); padding: 10px 11px; font: inherit; font-size: 14px; color: var(--text); background: #fff; outline: none; }
    input:focus, select:focus { border-color: #6ab7a6; box-shadow: 0 0 0 3px rgba(22, 134, 111, .12); }
    .span-2 { grid-column: 1 / -1; }
    .actions { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-top: 16px; }
    button.action { border: 0; border-radius: var(--radius); padding: 10px 12px; font-weight: 700; cursor: pointer; background: #e7efed; color: #20312f; min-height: 40px; }
    button.action.primary { background: var(--accent); color: #fff; }
    button.action.dark { background: #263b38; color: #fff; }
    button.action.danger { background: var(--danger-bg); color: var(--danger); }
    .status { margin-top: 14px; min-height: 22px; color: var(--muted); font-size: 13px; line-height: 1.5; }
    .status.error { color: var(--danger); }
    .mode-note { margin-top: 8px; color: var(--accent-dark); font-size: 13px; line-height: 1.5; }
    @media (max-width: 900px) { .page { grid-template-columns: 1fr; } aside { position: static; } header { flex-direction: column; align-items: stretch; } .chips { justify-content: flex-start; } }
    @media (max-width: 640px) { main { padding: 12px; } aside, section, header { padding: 14px; } .form-grid, .actions { grid-template-columns: 1fr; } .span-2 { grid-column: auto; } }
  </style>
</head>
<body>
  <div class="page">
    <aside>
      <div class="brand"><div class="mark">IP</div><div>AI 小说 IP<br>APP 设置</div></div>
      <nav>
        <button id="backHome">返回控制台</button>
        <button class="active">APP 设置</button>
      </nav>
      <div class="side-note">设置只保存在本机环境或本地 .env 文件中。不要截图分享真实 API Key。</div>
    </aside>
    <main>
      <header>
        <div>
          <h1>APP 设置</h1>
          <div class="header-sub">配置官方 OpenAI 或中转站 / 第三方 OpenAI 兼容 API。</div>
        </div>
        <div class="chips">
          <span id="keyStatus" class="chip">API Key：读取中</span>
          <span id="modelStatus" class="chip">模型：读取中</span>
          <span id="modeStatus" class="chip">模式：auto</span>
        </div>
      </header>
      <section>
        <h2>API Key 设置</h2>
        <div class="hint">API Key 不会在页面、日志或接口响应里明文显示。保存到 .env 后重启仍可用；仅本次运行只对当前 Web 服务进程有效。</div>
        <div class="form-grid">
          <label class="span-2">OpenAI API Key<input id="api_key" type="password" autocomplete="off" placeholder="输入你的 API Key；已配置时可留空只改其它项"></label>
          <label>OPENAI_MODEL<input id="api_model" placeholder="官方默认 gpt-4.1-mini；XRouter 推荐 gpt-5.5"></label>
          <label>OPENAI_API_MODE<select id="api_mode">
            <option value="auto">auto</option>
            <option value="responses">responses</option>
            <option value="chat_completions">chat_completions</option>
          </select></label>
          <label class="span-2">OPENAI_BASE_URL<input id="api_base_url" placeholder="中转站通常填写到 /v1，例如：https://example.com/v1"></label>
        </div>
        <div id="modeNote" class="mode-note">官方 OpenAI 通常不需要填写 OPENAI_BASE_URL；XRouter 推荐模型 gpt-5.5。</div>
        <div class="actions">
          <button class="action primary" id="saveApiKey">保存到 .env</button>
          <button class="action" id="useApiKeyOnce">仅本次运行</button>
          <button class="action dark" id="toggleApiKey">显示/隐藏</button>
          <button class="action danger" id="clearApiKey">清除本地配置</button>
        </div>
        <div id="statusText" class="status">正在读取配置...</div>
      </section>
    </main>
  </div>
  <script>
    const $ = (id) => document.getElementById(id);
    const urlToken = new URLSearchParams(location.search).get('token');
    const token = urlToken || sessionStorage.getItem('aiNovelToken') || '';
    if (urlToken) sessionStorage.setItem('aiNovelToken', urlToken);

    async function api(path, options = {}) {
      const headers = { 'Content-Type': 'application/json' };
      if (token) headers['X-AI-Novel-Token'] = token;
      const res = await fetch(path, { headers, ...options });
      const data = await res.json().catch(() => ({ error: '响应不是合法 JSON。' }));
      if (!res.ok) throw new Error(data.error || '请求失败');
      return data;
    }

    function setText(id, value) {
      $(id).textContent = value == null || value === '' ? '' : String(value);
    }

    function setStatus(message, isError = false) {
      $('statusText').textContent = message;
      $('statusText').className = isError ? 'status error' : 'status';
    }

    function updateModeNote() {
      const baseUrl = $('api_base_url').value.trim();
      const mode = $('api_mode').value;
      if (baseUrl && mode === 'auto') {
        $('modeNote').textContent = '检测到中转站地址：auto 会优先使用 chat_completions；XRouter 推荐模型 gpt-5.5。';
      } else if (baseUrl) {
        $('modeNote').textContent = '中转站通常只支持 /v1/chat/completions，推荐选择 chat_completions；XRouter 推荐模型 gpt-5.5。';
      } else if (mode === 'responses') {
        $('modeNote').textContent = 'responses 适合官方 OpenAI Responses API；很多中转站不支持。';
      } else {
        $('modeNote').textContent = '官方 OpenAI 通常不需要填写 OPENAI_BASE_URL；XRouter 推荐模型 gpt-5.5。';
      }
    }

    async function refreshSettings() {
      const settings = await api('/api/settings');
      setText('keyStatus', `API Key：${settings.api_key_configured ? settings.api_key_masked : '未配置'}`);
      $('keyStatus').className = settings.api_key_configured ? 'chip ok' : 'chip';
      setText('modelStatus', `模型：${settings.model || 'gpt-4.1-mini'}`);
      setText('modeStatus', `模式：${settings.api_mode || 'auto'}`);
      if (document.activeElement !== $('api_model')) $('api_model').value = settings.model || 'gpt-4.1-mini';
      if (document.activeElement !== $('api_base_url')) $('api_base_url').value = settings.base_url || '';
      if (document.activeElement !== $('api_mode')) $('api_mode').value = settings.api_mode || 'auto';
      updateModeNote();
      setStatus(settings.api_key_configured ? '已检测到 API Key。' : '尚未配置 API Key。');
    }

    async function saveSettings(persist) {
      try {
        const payload = {
          api_key: $('api_key').value,
          model: $('api_model').value,
          base_url: $('api_base_url').value,
          api_mode: $('api_mode').value,
          persist
        };
        const result = await api('/api/settings/api-key', { method: 'POST', body: JSON.stringify(payload) });
        $('api_key').value = '';
        setText('keyStatus', `API Key：${result.api_key_masked || '已配置'}`);
        setText('modelStatus', `模型：${result.model || 'gpt-4.1-mini'}`);
        setText('modeStatus', `模式：${result.api_mode || 'auto'}`);
        setStatus(persist ? '配置已保存到本地 .env。' : '配置已设置为仅本次运行使用。');
        await refreshSettings();
      } catch (err) {
        setStatus(err.message, true);
      }
    }

    $('backHome').onclick = () => {
      window.location.href = `/${token ? `?token=${encodeURIComponent(token)}` : ''}`;
    };
    $('saveApiKey').onclick = () => saveSettings(true);
    $('useApiKeyOnce').onclick = () => saveSettings(false);
    $('toggleApiKey').onclick = () => $('api_key').type = $('api_key').type === 'password' ? 'text' : 'password';
    $('clearApiKey').onclick = async () => {
      try {
        await api('/api/settings/clear-api-key', { method: 'POST', body: JSON.stringify({}) });
        $('api_key').value = '';
        $('api_base_url').value = '';
        $('api_mode').value = 'auto';
        setStatus('本地配置已清除。');
        await refreshSettings();
      } catch (err) {
        setStatus(err.message, true);
      }
    };
    $('api_base_url').addEventListener('input', updateModeNote);
    $('api_mode').addEventListener('change', updateModeNote);
    refreshSettings().catch((err) => setStatus(err.message, true));
  </script>
</body>
</html>
"""


VIDEO_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>视频化 MVP</title>
  <style>
    :root {
      --bg: #eef2f1;
      --side: #182322;
      --side-soft: #223230;
      --surface: #ffffff;
      --surface-2: #f7faf9;
      --text: #16201f;
      --muted: #667371;
      --border: #dbe4e2;
      --accent: #16866f;
      --accent-2: #0e6f5b;
      --amber: #b87912;
      --danger: #b33a35;
      --shadow: 0 14px 34px rgba(24, 35, 34, .08);
      --radius: 8px;
    }
    * { box-sizing: border-box; }
    body { margin: 0; background: var(--bg); color: var(--text); font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif; min-height: 100vh; overflow-x: hidden; }
    .app { display: grid; grid-template-columns: 236px minmax(0, 1fr); min-height: 100vh; }
    aside { background: var(--side); color: #e9f0ee; padding: 22px 16px; display: flex; flex-direction: column; gap: 22px; }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 17px; line-height: 1.3; }
    .mark { width: 34px; height: 34px; border-radius: var(--radius); background: #2fc19d; color: #08231f; display: grid; place-items: center; font-weight: 900; }
    nav { display: grid; gap: 6px; }
    nav button { border: 0; width: 100%; text-align: left; padding: 11px 12px; border-radius: var(--radius); background: transparent; color: #b9c8c5; font-size: 14px; cursor: pointer; }
    nav button.active, nav button:hover { background: var(--side-soft); color: #fff; }
    .side-note { margin-top: auto; font-size: 12px; line-height: 1.6; color: #a9bbb7; border-top: 1px solid #30413e; padding-top: 16px; }
    main { padding: 22px; display: grid; gap: 18px; align-content: start; min-width: 0; }
    header, section, .panel { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow); }
    header { padding: 16px 18px; display: flex; align-items: center; justify-content: space-between; gap: 16px; }
    h1 { margin: 0; font-size: 22px; letter-spacing: 0; }
    h2 { margin: 0; font-size: 17px; }
    .header-sub, .hint { color: var(--muted); font-size: 13px; line-height: 1.5; }
    .chips { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }
    .chip { border: 1px solid var(--border); background: var(--surface-2); border-radius: 999px; padding: 6px 10px; font-size: 12px; color: var(--muted); }
    .chip.ok { color: var(--accent-2); border-color: #b9ded5; background: #edf8f5; }
    .chip.warn { color: var(--amber); border-color: #ead3a6; background: #fff8e8; }
    .chip.danger { color: var(--danger); border-color: #efb9b6; background: #fff0ef; }
    .layout { display: grid; grid-template-columns: minmax(560px, 1fr) 390px; gap: 18px; min-width: 0; }
    section, .panel { padding: 16px; min-width: 0; }
    .left, .right { display: grid; gap: 18px; align-content: start; min-width: 0; }
    .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 14px; }
    button.action { border: 0; border-radius: var(--radius); padding: 10px 12px; font-weight: 700; cursor: pointer; background: #e7efed; color: #20312f; min-height: 40px; }
    button.action.primary { background: var(--accent); color: #fff; }
    button.action.dark { background: #263b38; color: #fff; }
    button.action.warn { background: #fff3d8; color: #8a5b0c; }
    button.action.danger { background: #ffe5e3; color: #9f2b27; }
    button.action:disabled { opacity: .55; cursor: not-allowed; }
    .summary-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-top: 14px; }
    .metric { border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface-2); padding: 12px; min-width: 0; }
    .metric strong { display: block; font-size: 20px; margin-bottom: 4px; overflow-wrap: anywhere; }
    .metric span { color: var(--muted); font-size: 12px; }
    .player-wrap { display: grid; grid-template-columns: minmax(230px, 315px) 1fr; gap: 16px; align-items: start; }
    .frame { aspect-ratio: 9 / 16; width: 100%; max-height: 640px; border-radius: var(--radius); border: 1px solid #1d2928; background: linear-gradient(180deg, #102221 0%, #213532 56%, #101817 100%); overflow: hidden; position: relative; color: #ecf5f3; }
    .actual-preview { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
    .layer { position: absolute; display: grid; place-items: center; border: 1px solid rgba(255,255,255,.32); color: #fff; text-align: center; font-size: 11px; line-height: 1.3; padding: 5px; overflow-wrap: anywhere; }
    .layer.background { inset: 0; background: linear-gradient(160deg, #244542, #121b1b); border: 0; color: rgba(255,255,255,.5); }
    .layer.character { width: 34%; min-height: 19%; border-radius: 8px; background: rgba(47, 193, 157, .46); }
    .layer.prop { width: 23%; min-height: 9%; border-radius: 7px; background: rgba(184, 121, 18, .5); }
    .subtitle { position: absolute; left: 8%; right: 8%; bottom: 7%; min-height: 44px; padding: 8px 10px; border-radius: 7px; background: rgba(0,0,0,.55); color: #fff; font-size: 12px; line-height: 1.45; overflow-wrap: anywhere; }
    .progress { height: 8px; border-radius: 999px; background: #dce6e3; overflow: hidden; margin: 12px 0; }
    .progress > div { height: 100%; width: 0; background: var(--accent); transition: width .15s linear; }
    .player-controls { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
    .player-meta { display: grid; gap: 9px; color: var(--muted); font-size: 13px; line-height: 1.55; }
    .player-meta strong { color: var(--text); }
    .stage-list, .shot-list, .issue-list { display: grid; gap: 8px; margin-top: 14px; }
    .stage, .shot, .issue { border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface-2); padding: 10px; min-width: 0; }
    .stage { display: grid; grid-template-columns: 18px 1fr auto; align-items: center; gap: 8px; }
    .dot { width: 11px; height: 11px; border-radius: 50%; background: #b9c5c2; }
    .stage.success .dot { background: var(--accent); }
    .stage.failed .dot { background: var(--danger); }
    .stage.running .dot { background: var(--amber); }
    .shot { cursor: pointer; }
    .shot.active { border-color: #8bcabe; background: #edf8f5; }
    .shot-title { display: flex; justify-content: space-between; gap: 10px; font-weight: 700; }
    .shot-text { margin-top: 6px; color: var(--muted); font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
    .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0 10px; }
    .tabs button { border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface-2); color: #34413f; padding: 8px 10px; cursor: pointer; font-size: 13px; }
    .tabs button.active { background: #e2f3ef; border-color: #abd7ce; color: var(--accent-2); font-weight: 700; }
    .tabs button.missing { color: #8a5b0c; background: #fff8e8; }
    .preview, .console { border-radius: var(--radius); overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; line-height: 1.55; }
    .preview { border: 1px solid var(--border); background: #fbfdfc; min-height: 300px; max-height: 48vh; padding: 14px; }
    .console { background: #111b1a; color: #d9e7e4; min-height: 160px; max-height: 280px; padding: 12px; }
    .path-list { display: grid; gap: 8px; color: var(--muted); font-size: 13px; }
    .path-list code { color: var(--text); overflow-wrap: anywhere; }
    @media (max-width: 1120px) { .app { grid-template-columns: 1fr; } aside { position: static; } .layout, .player-wrap { grid-template-columns: 1fr; } .summary-grid { grid-template-columns: 1fr 1fr; } .frame { max-width: 330px; } }
    @media (max-width: 640px) { main { padding: 12px; } aside, header, section, .panel { padding: 14px; } header { flex-direction: column; align-items: stretch; } .chips { justify-content: flex-start; } .summary-grid, .actions, .player-controls { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <div class="app" id="videoPage">
    <aside>
      <div class="brand"><div class="mark">VID</div><div>AI 小说 IP<br>视频化 MVP</div></div>
      <nav>
        <button id="backHome">返回控制台</button>
        <button id="openAppSettings">APP 设置</button>
        <button class="active" data-jump="overview">视频概览</button>
        <button data-jump="player">分镜预览</button>
        <button data-jump="artifacts">视频文件</button>
        <button data-jump="logs">任务输出</button>
      </nav>
      <div class="side-note">当前页面支持查看静态预览、渲染视频路径与规则质检；不包含图生视频、配音或自动发布。</div>
    </aside>
    <main>
      <header>
        <div>
          <h1>视频化 MVP</h1>
          <div class="header-sub">从镜头表和图片资产生成静态预览、5 秒 MP4 与规则质检报告。</div>
        </div>
        <div class="chips">
          <span id="videoStatus" class="chip">视频：未读取</span>
          <span id="jobStatus" class="chip">任务：idle</span>
          <span id="keyStatus" class="chip">API Key：未检测</span>
          <span id="jobIdStatus" class="chip">job_id：无</span>
        </div>
      </header>
      <div class="layout">
        <div class="left">
          <section id="overview">
            <h2>运行控制</h2>
            <div class="hint">数据层生成不消耗额度；静态预览、视频渲染和质检由命令行最小链路完成。</div>
            <div class="actions">
              <button class="action primary" id="runVideoMock">生成数据层</button>
              <button class="action dark" id="runVideoReal">重新生成</button>
              <button class="action" id="refreshVideo">刷新状态</button>
              <button class="action danger" id="cancelJob" disabled>取消任务</button>
            </div>
            <div class="summary-grid">
              <div class="metric"><strong id="shotCount">0</strong><span>镜头数</span></div>
              <div class="metric"><strong id="durationCount">0s</strong><span>总时长</span></div>
              <div class="metric"><strong id="assetCount">0/0</strong><span>待生成资产</span></div>
              <div class="metric"><strong id="reviewStatus">0</strong><span>提示词</span></div>
            </div>
            <div class="stage-list" id="stageList"></div>
          </section>
          <section id="player">
            <h2>分镜数据预览</h2>
            <div class="hint">这里按镜头表展示时长、动作、场景和所需资产，不产出视频文件。</div>
            <div class="player-wrap" style="margin-top:14px">
              <div>
                <div class="frame" id="mockFrame">
                  <img class="actual-preview" id="shotPreviewImage" alt="当前镜头静态预览" hidden>
                  <div class="subtitle" id="subtitleBox">暂无镜头。</div>
                </div>
                <div class="progress"><div id="playProgress"></div></div>
                <div class="player-controls">
                  <button class="action" id="prevShot">上一镜</button>
                  <button class="action primary" id="playPause">播放</button>
                  <button class="action" id="nextShot">下一镜</button>
                  <button class="action" id="restartShot">重播</button>
                </div>
              </div>
              <div class="player-meta">
                <div><strong id="currentShotId">无</strong></div>
                <div id="currentShotGoal">暂无镜头计划。</div>
                <div id="currentShotScene"></div>
                <div id="currentShotVoiceover"></div>
                <a id="renderedVideoLink" hidden target="_blank" rel="noopener">渲染视频尚未生成</a>
              </div>
            </div>
          </section>
          <section>
            <h2>镜头列表</h2>
            <div class="shot-list" id="shotList"></div>
          </section>
        </div>
        <div class="right">
          <div class="panel" id="artifacts">
            <h2>视频文件</h2>
            <div class="tabs" id="artifactTabs"></div>
            <pre class="preview" id="artifactPreview">选择一个视频产物查看内容。</pre>
          </div>
          <div class="panel">
            <h2>资产与提示词</h2>
            <div class="issue-list" id="issueList"></div>
          </div>
          <div class="panel" id="logs">
            <h2>任务输出</h2>
            <div class="console" id="consoleOutput">暂无任务。</div>
          </div>
          <div class="panel">
            <h2>文件位置</h2>
            <div class="path-list">
              <div>项目：<code id="projectDir"></code></div>
              <div>视频：<code id="videoDir"></code></div>
            </div>
          </div>
        </div>
      </div>
    </main>
  </div>
  <script>
    const $ = (id) => document.getElementById(id);
    const urlToken = new URLSearchParams(location.search).get('token');
    const token = urlToken || sessionStorage.getItem('aiNovelToken') || '';
    if (urlToken) sessionStorage.setItem('aiNovelToken', urlToken);
    const state = { artifacts: [], shots: [], currentArtifact: 'visual_prompts', currentShotIndex: 0, preview: null, playing: false, startedAt: 0, elapsedBeforePause: 0, frameRequest: null, polling: null };

    async function api(path, options = {}) {
      const headers = { 'Content-Type': 'application/json' };
      if (token) headers['X-AI-Novel-Token'] = token;
      const res = await fetch(path, { headers, ...options });
      const data = await res.json().catch(() => ({ error: '响应不是合法 JSON。' }));
      if (!res.ok) throw new Error(data.error || '请求失败');
      return data;
    }

    function setText(id, value) {
      $(id).textContent = value == null || value === '' ? '' : String(value);
    }

    function make(tag, className, text) {
      const node = document.createElement(tag);
      if (className) node.className = className;
      if (text != null) node.textContent = text;
      return node;
    }

    function renderStages(manifest) {
      const wrap = $('stageList');
      wrap.replaceChildren();
      const stages = manifest?.stages || [];
      if (!stages.length) {
        wrap.appendChild(make('div', 'hint', '暂无视频化运行记录。'));
        return;
      }
      stages.forEach((stage, i) => {
        const status = ['success', 'failed', 'running'].includes(stage.status) ? stage.status : '';
        const row = make('div', `stage ${status}`, null);
        row.appendChild(make('div', 'dot', null));
        const middle = make('div', null, null);
        middle.appendChild(make('strong', null, `${i + 1}. ${stage.agent || ''}`));
        middle.appendChild(document.createElement('br'));
        middle.appendChild(make('small', null, stage.stage || ''));
        row.appendChild(middle);
        row.appendChild(make('small', null, stage.status || ''));
        wrap.appendChild(row);
      });
    }

    function renderShots(shots) {
      state.shots = shots || [];
      const wrap = $('shotList');
      wrap.replaceChildren();
      if (!state.shots.length) {
        wrap.appendChild(make('div', 'hint', '暂无镜头计划。请先运行视频化 MVP。'));
        renderCurrentShot();
        return;
      }
      if (state.currentShotIndex >= state.shots.length) state.currentShotIndex = 0;
      state.shots.forEach((shot, index) => {
        const row = make('div', `shot ${index === state.currentShotIndex ? 'active' : ''}`, null);
        const title = make('div', 'shot-title', null);
        title.appendChild(make('span', null, shot.shot_id || `shot_${index + 1}`));
        title.appendChild(make('span', null, `${shot.duration_sec || 0}s`));
        row.appendChild(title);
        row.appendChild(make('div', 'shot-text', shot.visual_goal || ''));
        row.onclick = () => selectShot(index);
        wrap.appendChild(row);
      });
    }

    function renderArtifacts(artifacts) {
      state.artifacts = artifacts || [];
      const tabs = $('artifactTabs');
      tabs.replaceChildren();
      state.artifacts.forEach((item) => {
        const btn = document.createElement('button');
        btn.dataset.name = item.name;
        btn.textContent = `${item.label}${item.exists ? '' : ' · 未生成'}`;
        btn.className = `${item.name === state.currentArtifact ? 'active ' : ''}${item.exists ? '' : 'missing'}`.trim();
        btn.onclick = () => loadArtifact(item.name);
        tabs.appendChild(btn);
      });
    }

    async function loadArtifact(name) {
      state.currentArtifact = name;
      document.querySelectorAll('#artifactTabs button').forEach((btn) => btn.classList.toggle('active', btn.dataset.name === name));
      const item = state.artifacts.find((x) => x.name === name);
      if (!item || !item.exists) {
        $('artifactPreview').textContent = '该视频产物尚未生成。';
        return;
      }
      try {
        const data = await api(`/api/video/artifact?name=${encodeURIComponent(name)}`);
        $('artifactPreview').textContent = `${data.warning ? data.warning + '\n\n' : ''}${data.content || ''}`;
      } catch (err) {
        $('artifactPreview').textContent = `读取失败：${err.message}`;
      }
    }

    function renderIssues(data) {
      const wrap = $('issueList');
      wrap.replaceChildren();
      const summary = data.summary || {};
      const lines = [
        `待生成资产：${summary.pending_asset_count || 0}`,
        `视觉提示词：${summary.prompt_count || 0}`,
        `质检：${summary.review_status || '未生成'}${summary.review_score == null ? '' : ` / ${summary.review_score} 分`}`
      ];
      if (summary.render_error) {
        lines.push(`渲染失败：${summary.render_error}`);
        if (summary.render_error.toLowerCase().includes('ffmpeg')) lines.push('安装 FFmpeg 或配置 FFMPEG_BINARY。');
      }
      (data.quality_report?.checks || []).filter((check) => check.status !== 'passed').forEach((check) => lines.push(`质检问题：${check.message || check.name}`));
      (data.quality_report?.recommendations || []).forEach((item) => lines.push(`建议：${item}`));
      (data.warnings || []).forEach((warning) => lines.push(warning));
      lines.forEach((line) => wrap.appendChild(make('div', 'issue', line)));
    }

    async function selectShot(index) {
      if (!state.shots.length) {
        renderCurrentShot();
        return;
      }
      state.currentShotIndex = Math.max(0, Math.min(index, state.shots.length - 1));
      state.elapsedBeforePause = 0;
      stopPlayback(false);
      renderShots(state.shots);
      renderCurrentShot();
      const shot = state.shots[state.currentShotIndex];
      if (shot?.preview_image_exists) {
        state.preview = null;
        renderFrame(null);
        return;
      }
      if (!shot || !shot.preview_exists) {
        state.preview = null;
        renderFrame(null);
        return;
      }
      try {
        const data = await api(`/api/video/preview?shot_id=${encodeURIComponent(shot.shot_id)}`);
        state.preview = data.preview;
        renderFrame(state.preview);
      } catch (err) {
        state.preview = null;
        $('subtitleBox').textContent = err.message;
      }
    }

    function renderCurrentShot() {
      const shot = state.shots[state.currentShotIndex];
      if (!shot) {
        setText('currentShotId', '无');
        setText('currentShotGoal', '暂无镜头计划。');
        setText('currentShotScene', '');
        setText('currentShotVoiceover', '');
        renderFrame(null);
        return;
      }
      setText('currentShotId', `${shot.shot_id || ''} · ${shot.duration_sec || 0}s`);
      setText('currentShotGoal', shot.visual_goal || '');
      setText('currentShotScene', `场景：${shot.location || '未设置'} / ${shot.mood || '未设置'} / ${shot.camera_movement || '无运动'}`);
      setText('currentShotVoiceover', '');
      const previewImage = $('shotPreviewImage');
      if (shot.preview_image_exists) {
        previewImage.hidden = false;
        previewImage.src = `/video-media?kind=preview&shot_id=${encodeURIComponent(shot.shot_id)}${token ? `&token=${encodeURIComponent(token)}` : ''}`;
      } else {
        previewImage.hidden = true;
        previewImage.removeAttribute('src');
      }
      const videoLink = $('renderedVideoLink');
      if (shot.rendered_video_exists) {
        videoLink.hidden = false;
        videoLink.href = `/video-media?kind=rendered&shot_id=${encodeURIComponent(shot.shot_id)}${token ? `&token=${encodeURIComponent(token)}` : ''}`;
        videoLink.textContent = `打开渲染视频：${shot.rendered_video_path || ''}`;
      } else {
        videoLink.hidden = true;
      }
    }

    function renderFrame(preview) {
      const frame = $('mockFrame');
      frame.querySelectorAll('.layer').forEach((node) => node.remove());
      const subtitle = $('subtitleBox');
      if (!preview) {
        subtitle.textContent = $('shotPreviewImage').hidden ? '暂无可播放预览。' : '静态预览图已生成。';
        $('playProgress').style.width = '0%';
        return;
      }
      const layers = [...(preview.layers || [])].sort((a, b) => (a.z_index || 0) - (b.z_index || 0));
      layers.forEach((layer) => {
        const div = make('div', `layer ${layer.type || ''}`, layer.asset_id || layer.layer_id || '');
        if (layer.type !== 'background') {
          const x = layer.position?.x == null ? 540 : Number(layer.position.x);
          const y = layer.position?.y == null ? 960 : Number(layer.position.y);
          div.style.left = `${Math.max(2, Math.min(88, (x / 1080) * 100 - 12))}%`;
          div.style.top = `${Math.max(2, Math.min(86, (y / 1920) * 100 - 6))}%`;
          div.style.transform = `scale(${layer.scale || 1})`;
        }
        frame.insertBefore(div, subtitle);
      });
      subtitle.textContent = preview.subtitle || preview.voiceover || '无字幕。';
      setText('currentShotVoiceover', `旁白：${preview.voiceover || '无'}`);
      $('playProgress').style.width = '0%';
    }

    function stopPlayback(resetButton = true) {
      state.playing = false;
      if (state.frameRequest) cancelAnimationFrame(state.frameRequest);
      state.frameRequest = null;
      if (resetButton) $('playPause').textContent = '播放';
    }

    function tickPlayback() {
      if (!state.playing) return;
      const shot = state.shots[state.currentShotIndex];
      const durationMs = Math.max(1, Number(shot?.duration_sec || state.preview?.duration_sec || 1)) * 1000;
      const elapsed = state.elapsedBeforePause + performance.now() - state.startedAt;
      const progress = Math.min(1, elapsed / durationMs);
      $('playProgress').style.width = `${Math.round(progress * 100)}%`;
      if (progress >= 1) {
        if (state.currentShotIndex < state.shots.length - 1) {
          state.currentShotIndex += 1;
          state.elapsedBeforePause = 0;
          state.startedAt = performance.now();
          renderShots(state.shots);
        } else {
          stopPlayback();
        }
        return;
      }
      state.frameRequest = requestAnimationFrame(tickPlayback);
    }

    function togglePlayback() {
      if (!state.shots.length) return;
      if (state.playing) {
        state.elapsedBeforePause += performance.now() - state.startedAt;
        stopPlayback();
        return;
      }
      state.playing = true;
      state.startedAt = performance.now();
      $('playPause').textContent = '暂停';
      tickPlayback();
    }

    function setButtonsDisabled(running) {
      ['runVideoMock','runVideoReal','refreshVideo'].forEach((id) => $(id).disabled = running);
      $('cancelJob').disabled = !running;
    }

    function updateJob(job) {
      const status = job.status || 'idle';
      setText('jobStatus', `任务：${status}`);
      $('jobStatus').className = status === 'completed' ? 'chip ok' : status === 'running' ? 'chip warn' : status === 'failed' || status === 'cancelled' ? 'chip danger' : 'chip';
      setText('jobIdStatus', `job_id：${job.job_id || '无'}`);
      const consoleEl = $('consoleOutput');
      consoleEl.textContent = job.output || job.error || '暂无任务。';
      consoleEl.scrollTop = consoleEl.scrollHeight;
      setButtonsDisabled(status === 'running');
    }

    async function refresh() {
      const data = await api('/api/video/state');
      const summary = data.summary || {};
      setText('projectDir', data.project_dir || '');
      setText('videoDir', data.video_dir || '');
      setText('videoStatus', `视频：${summary.status || '未生成'}`);
      $('videoStatus').className = summary.status === 'completed' || summary.status === 'generated' ? 'chip ok' : summary.status === 'failed' ? 'chip danger' : 'chip warn';
      setText('keyStatus', `API Key：${data.settings?.api_key_configured ? data.settings.api_key_masked : '未配置'}`);
      $('keyStatus').className = data.settings?.api_key_configured ? 'chip ok' : 'chip warn';
      setText('shotCount', summary.shot_count || 0);
      setText('durationCount', `${summary.total_duration_sec || 0}s`);
      setText('assetCount', `${summary.pending_asset_count || 0}/${summary.asset_count || 0}`);
      setText('reviewStatus', summary.prompt_count || 0);
      renderStages(data.manifest);
      renderShots(data.shots || []);
      if (state.shots.length) await selectShot(state.currentShotIndex);
      else renderCurrentShot();
      renderArtifacts(data.artifacts || []);
      renderIssues(data);
      updateJob(data.job || {});
      const preferred = data.artifacts?.find((x) => x.name === state.currentArtifact && x.exists) || data.artifacts?.find((x) => x.exists);
      if (preferred) await loadArtifact(preferred.name);
    }

    async function pollJob() {
      const job = await api('/api/job');
      updateJob(job);
      if (job.status === 'running') return;
      clearInterval(state.polling);
      state.polling = null;
      await refresh();
    }

    async function startJob(path, payload = {}) {
      try {
        const job = await api(path, { method: 'POST', body: JSON.stringify(payload) });
        updateJob(job);
        if (!state.polling) state.polling = setInterval(pollJob, 800);
      } catch (err) {
        $('consoleOutput').textContent = err.message;
      }
    }

    async function runVideo(mode) {
      await startJob('/api/video/run', { mode });
    }

    $('backHome').onclick = () => {
      window.location.href = `/${token ? `?token=${encodeURIComponent(token)}` : ''}`;
    };
    $('openAppSettings').onclick = () => {
      window.location.href = `/settings${token ? `?token=${encodeURIComponent(token)}` : ''}`;
    };
    $('runVideoMock').onclick = () => runVideo('mock');
    $('runVideoReal').onclick = () => runVideo('real');
    $('refreshVideo').onclick = () => refresh().catch((err) => $('consoleOutput').textContent = err.message);
    $('cancelJob').onclick = () => startJob('/api/cancel');
    $('prevShot').onclick = () => selectShot(state.currentShotIndex - 1);
    $('nextShot').onclick = () => selectShot(state.currentShotIndex + 1);
    $('restartShot').onclick = () => { state.elapsedBeforePause = 0; $('playProgress').style.width = '0%'; if (state.playing) state.startedAt = performance.now(); };
    $('playPause').onclick = togglePlayback;
    document.querySelectorAll('nav button[data-jump]').forEach((btn) => btn.onclick = () => document.getElementById(btn.dataset.jump).scrollIntoView({ behavior: 'smooth', block: 'start' }));
    refresh().catch((err) => $('consoleOutput').textContent = err.message);
  </script>
</body>
</html>
"""


INDEX_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AI 小说 IP 孵化控制台</title>
  <style>
    :root {
      --bg: #eef2f1;
      --side: #182322;
      --side-soft: #223230;
      --surface: #ffffff;
      --surface-2: #f7faf9;
      --text: #16201f;
      --muted: #667371;
      --border: #dbe4e2;
      --accent: #16866f;
      --accent-2: #0e6f5b;
      --amber: #b87912;
      --danger: #b33a35;
      --shadow: 0 14px 34px rgba(24, 35, 34, .08);
      --radius: 8px;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif;
      min-height: 100vh;
      overflow-x: hidden;
    }
    .app { display: grid; grid-template-columns: 236px 1fr; min-height: 100vh; }
    aside { background: var(--side); color: #e9f0ee; padding: 22px 16px; display: flex; flex-direction: column; gap: 22px; }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 17px; line-height: 1.3; }
    .mark { width: 34px; height: 34px; border-radius: 8px; background: #2fc19d; color: #08231f; display: grid; place-items: center; font-weight: 900; }
    nav { display: grid; gap: 6px; }
    nav button { border: 0; width: 100%; text-align: left; padding: 11px 12px; border-radius: var(--radius); background: transparent; color: #b9c8c5; font-size: 14px; cursor: pointer; }
    nav button.active, nav button:hover { background: var(--side-soft); color: #fff; }
    .side-note { margin-top: auto; font-size: 12px; line-height: 1.6; color: #a9bbb7; border-top: 1px solid #30413e; padding-top: 16px; }
    main { padding: 22px; display: grid; grid-template-rows: auto 1fr; gap: 18px; min-width: 0; }
    header { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow); padding: 16px 18px; display: flex; align-items: center; justify-content: space-between; gap: 16px; }
    h1 { margin: 0; font-size: 22px; letter-spacing: 0; }
    h2 { margin: 0; font-size: 17px; }
    .header-sub { margin-top: 4px; color: var(--muted); font-size: 13px; line-height: 1.5; }
    .status-row { display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; }
    .chip { border: 1px solid var(--border); background: var(--surface-2); border-radius: 999px; padding: 6px 10px; font-size: 12px; color: var(--muted); }
    .chip.ok { color: var(--accent-2); border-color: #b9ded5; background: #edf8f5; }
    .chip.warn { color: var(--amber); border-color: #ead3a6; background: #fff8e8; }
    .chip.danger { color: var(--danger); border-color: #efb9b6; background: #fff0ef; }
    .grid { display: grid; grid-template-columns: minmax(520px, 1fr) 372px; gap: 18px; min-height: 0; }
    section, .panel { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow); }
    section { padding: 18px; min-width: 0; }
    .right { display: grid; gap: 18px; align-content: start; min-width: 0; }
    .panel { padding: 16px; min-width: 0; }
    .section-title { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 14px; }
    .hint { color: var(--muted); font-size: 13px; line-height: 1.5; }
    .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
    label { display: grid; gap: 7px; color: #33413f; font-size: 13px; font-weight: 650; }
    input, textarea, select { width: 100%; border: 1px solid var(--border); border-radius: var(--radius); padding: 10px 11px; font: inherit; font-size: 14px; color: var(--text); background: #fff; outline: none; }
    input:focus, textarea:focus, select:focus { border-color: #6ab7a6; box-shadow: 0 0 0 3px rgba(22, 134, 111, .12); }
    textarea { min-height: 96px; resize: vertical; line-height: 1.55; }
    .span-2 { grid-column: 1 / -1; }
    .toggle-line { display: flex; align-items: center; gap: 10px; min-height: 40px; }
    .toggle-line input { width: 18px; height: 18px; }
    .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 14px; }
    button.action { border: 0; border-radius: var(--radius); padding: 10px 12px; font-weight: 700; cursor: pointer; background: #e7efed; color: #20312f; min-height: 40px; }
    button.action.primary { background: var(--accent); color: #fff; }
    button.action.dark { background: #263b38; color: #fff; }
    button.action.warn { background: #fff3d8; color: #8a5b0c; }
    button.action.danger { background: #ffe5e3; color: #9f2b27; }
    button.action:disabled { opacity: .55; cursor: not-allowed; }
    .stage-list { display: grid; gap: 8px; margin-top: 14px; }
    .stage { display: grid; grid-template-columns: 24px 1fr auto; align-items: center; gap: 8px; padding: 8px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface-2); }
    .dot { width: 12px; height: 12px; border-radius: 50%; background: #b9c5c2; }
    .stage.success .dot { background: var(--accent); }
    .stage.failed .dot { background: var(--danger); }
    .stage.running .dot { background: var(--amber); }
    .stage small { color: var(--muted); font-size: 12px; }
    .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin: 18px 0 10px; }
    .tabs button { border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface-2); color: #34413f; padding: 8px 10px; cursor: pointer; font-size: 13px; }
    .tabs button.active { background: #e2f3ef; border-color: #abd7ce; color: var(--accent-2); font-weight: 700; }
    .tabs button.missing { color: #8a5b0c; background: #fff8e8; }
    .preview { border: 1px solid var(--border); border-radius: var(--radius); background: #fbfdfc; min-height: 360px; max-height: 52vh; overflow: auto; padding: 14px; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", Arial, sans-serif; line-height: 1.65; font-size: 14px; min-width: 0; max-width: 100%; }
    pre.preview { font-family: Consolas, "Cascadia Mono", monospace; font-size: 13px; line-height: 1.55; }
    .console { background: #111b1a; color: #d9e7e4; border-radius: var(--radius); padding: 12px; min-height: 170px; max-height: 270px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; line-height: 1.5; }
    .path-list { display: grid; gap: 8px; color: var(--muted); font-size: 13px; }
    .path-list code { color: var(--text); overflow-wrap: anywhere; }
    .quick-links { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 12px; }
    .api-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 12px; }
    @media (max-width: 1040px) { .app { grid-template-columns: 1fr; } aside { position: static; } .grid { grid-template-columns: 1fr; } .form-grid { grid-template-columns: 1fr; } .span-2 { grid-column: auto; } }
    @media (max-width: 640px) { main { padding: 12px; gap: 12px; } aside { padding: 16px 12px; gap: 14px; } header { flex-direction: column; align-items: stretch; padding: 14px; } h1 { font-size: 20px; } .status-row { justify-content: flex-start; } section, .panel { padding: 14px; } .section-title { flex-direction: column; align-items: stretch; } .actions, .api-actions, .quick-links { grid-template-columns: 1fr; } .tabs { gap: 7px; } .tabs button { max-width: 100%; white-space: normal; } .preview { min-height: 300px; max-height: 60vh; } }
  </style>
</head>
<body>
  <div class="app">
    <aside>
      <div class="brand"><div class="mark">IP</div><div>AI 小说 IP<br>孵化控制台</div></div>
      <nav>
        <button class="active" data-jump="settings">项目设定</button>
        <button id="openAppSettings">APP 设置</button>
        <button id="openVideoMvp">视频化 MVP</button>
        <button data-jump="pipeline">生成流程</button>
        <button data-jump="preview">输出预览</button>
        <button data-jump="logs">日志诊断</button>
        <button data-jump="files">文件管理</button>
      </nav>
      <div class="side-note">本控制台只允许本机访问，并使用启动 URL 中的 token 防误触。不要通过内网穿透或公网暴露。</div>
    </aside>
    <main>
      <header>
        <div>
          <h1>AI 小说 IP 孵化控制台</h1>
          <div class="header-sub">本地轻量调试台：编辑设定、配置本地 API Key、运行流程、查看输出和失败原因。</div>
        </div>
        <div class="status-row">
          <span id="manifestStatus" class="chip">项目状态：未读取</span>
          <span id="jobStatus" class="chip">任务：idle</span>
          <span id="keyStatus" class="chip">API Key：未检测</span>
          <span id="modelStatus" class="chip">模型：gpt-4.1-mini</span>
          <span id="jobIdStatus" class="chip">job_id：无</span>
        </div>
      </header>
      <div class="grid">
        <section id="settings">
          <div class="section-title">
            <div>
              <h2>基础设定</h2>
              <div class="hint">这些内容会保存到 input/project_input.json。点击 Mock 或真实 LLM 时会先自动保存。</div>
            </div>
            <button class="action primary" id="saveInput">保存设定</button>
          </div>
          <div class="form-grid">
            <label>题材/类型<input id="genre"></label>
            <label>主角设定<input id="main_character"></label>
            <label class="span-2">一句话创意<textarea id="basic_idea"></textarea></label>
            <label>风格要求<input id="style"></label>
            <label>目标读者<input id="target_reader"></label>
            <label>第一阶段章节数<input id="chapter_count" type="number" min="1"></label>
            <label class="toggle-line"><input id="adaptation_priority" type="checkbox">优先考虑短视频/漫剧改编</label>
            <label class="span-2">禁用元素<textarea id="forbidden_elements" placeholder="每行一条"></textarea></label>
          </div>
          <div id="preview">
            <div class="tabs" id="artifactTabs"></div>
            <pre class="preview" id="artifactPreview">选择一个输出文件查看内容。</pre>
          </div>
        </section>
        <div class="right">
          <div class="panel" id="pipeline">
            <h2>运行控制</h2>
            <div class="hint">真实 LLM 模式会消耗 API 额度，请确认后再运行。</div>
            <div class="form-grid" style="margin-top:12px">
              <label>stop-after<select id="stop_after"><option value="">不停止</option></select></label>
              <label>resume-from<select id="resume_from"><option value="">从头开始</option></select></label>
              <label class="toggle-line span-2"><input id="debug" type="checkbox">启用 debug 输出</label>
            </div>
            <div class="actions">
              <button class="action primary" id="runMock">Mock 生成</button>
              <button class="action dark" id="runReal">真实 LLM</button>
              <button class="action" id="runValidate">验证项目</button>
              <button class="action warn" id="runDiagnose">生成诊断</button>
              <button class="action danger span-2" id="cancelJob" disabled>取消任务</button>
            </div>
            <div class="quick-links">
              <button class="action danger" id="viewError">查看错误报告</button>
              <button class="action warn" id="viewDiagnostic">查看诊断报告</button>
            </div>
            <div class="stage-list" id="stageList"></div>
          </div>
          <div class="panel" id="logs">
            <h2>任务输出</h2>
            <div class="console" id="consoleOutput">暂无任务。</div>
          </div>
          <div class="panel" id="files">
            <h2>文件位置</h2>
            <div class="path-list">
              <div>输入：<code id="inputPath"></code></div>
              <div>项目：<code id="projectDir"></code></div>
            </div>
          </div>
        </div>
      </div>
    </main>
  </div>
  <script>
    const $ = (id) => document.getElementById(id);
    const urlToken = new URLSearchParams(location.search).get('token');
    const token = urlToken || sessionStorage.getItem('aiNovelToken') || '';
    if (urlToken) sessionStorage.setItem('aiNovelToken', urlToken);
    const state = { artifacts: [], currentArtifact: 'final', polling: null };

    async function api(path, options = {}) {
      const headers = { 'Content-Type': 'application/json' };
      if (token) headers['X-AI-Novel-Token'] = token;
      const res = await fetch(path, { headers, ...options });
      const data = await res.json().catch(() => ({ error: '响应不是合法 JSON。' }));
      if (!res.ok) throw new Error(data.error || '请求失败');
      return data;
    }

    function setText(id, value) {
      $(id).textContent = value == null || value === '' ? '' : String(value);
    }

    function make(tag, className, text) {
      const node = document.createElement(tag);
      if (className) node.className = className;
      if (text != null) node.textContent = text;
      return node;
    }

    function formData() {
      return {
        genre: $('genre').value,
        basic_idea: $('basic_idea').value,
        main_character: $('main_character').value,
        style: $('style').value,
        target_reader: $('target_reader').value,
        adaptation_priority: $('adaptation_priority').checked,
        chapter_count: Number($('chapter_count').value || 1),
        forbidden_elements: $('forbidden_elements').value.split('\n').map((x) => x.trim()).filter(Boolean)
      };
    }

    async function saveInputOrThrow() {
      await api('/api/input', { method: 'POST', body: JSON.stringify(formData()) });
    }

    function fillForm(input) {
      $('genre').value = input.genre || '';
      $('basic_idea').value = input.basic_idea || '';
      $('main_character').value = input.main_character || '';
      $('style').value = input.style || '';
      $('target_reader').value = input.target_reader || '';
      $('adaptation_priority').checked = !!input.adaptation_priority;
      $('chapter_count').value = input.chapter_count || 1;
      $('forbidden_elements').value = (input.forbidden_elements || []).join('\n');
    }

    function fillSelects(data) {
      const stop = $('stop_after');
      const resume = $('resume_from');
      if (stop.options.length === 1) data.all_stage_ids.forEach((id) => stop.append(new Option(id, id)));
      if (resume.options.length === 1) data.stage_ids.forEach((id) => resume.append(new Option(id, id)));
    }

    function renderStages(manifest) {
      const wrap = $('stageList');
      wrap.replaceChildren();
      const stages = manifest?.stages || [];
      if (!stages.length) {
        wrap.appendChild(make('div', 'hint', '暂无运行记录。'));
        return;
      }
      stages.forEach((stage, i) => {
        const status = ['success', 'failed', 'running'].includes(stage.status) ? stage.status : '';
        const row = make('div', `stage ${status}`, null);
        row.appendChild(make('div', 'dot', null));
        const middle = make('div', null, null);
        middle.appendChild(make('strong', null, `${i + 1}. ${stage.agent || ''}`));
        middle.appendChild(document.createElement('br'));
        middle.appendChild(make('small', null, stage.stage || ''));
        row.appendChild(middle);
        row.appendChild(make('small', null, stage.status || ''));
        wrap.appendChild(row);
      });
    }

    function renderArtifacts(artifacts) {
      state.artifacts = artifacts;
      const tabs = $('artifactTabs');
      tabs.replaceChildren();
      artifacts.forEach((item) => {
        const btn = document.createElement('button');
        btn.dataset.name = item.name;
        btn.textContent = `${item.label}${item.exists ? '' : ' · 未生成'}`;
        btn.className = `${item.name === state.currentArtifact ? 'active ' : ''}${item.exists ? '' : 'missing'}`.trim();
        btn.onclick = () => loadArtifact(item.name);
        tabs.appendChild(btn);
      });
    }

    async function loadArtifact(name) {
      state.currentArtifact = name;
      document.querySelectorAll('#artifactTabs button').forEach((btn) => btn.classList.toggle('active', btn.dataset.name === name));
      const item = state.artifacts.find((x) => x.name === name);
      if (!item || !item.exists) {
        $('artifactPreview').textContent = '该文件尚未生成。';
        return;
      }
      try {
        const data = await api(`/api/artifact?name=${encodeURIComponent(name)}`);
        $('artifactPreview').textContent = `${data.warning ? data.warning + '\n\n' : ''}${data.content || ''}`;
      } catch (err) {
        $('artifactPreview').textContent = `读取失败：${err.message}`;
      }
    }

    function setButtonsDisabled(running) {
      ['saveInput','runMock','runReal','runValidate','runDiagnose'].forEach((id) => $(id).disabled = running);
      $('cancelJob').disabled = !running;
    }

    function updateJob(job) {
      const status = job.status || 'idle';
      setText('jobStatus', `任务：${status}`);
      $('jobStatus').className = status === 'completed' ? 'chip ok' : status === 'running' ? 'chip warn' : status === 'failed' || status === 'cancelled' ? 'chip danger' : 'chip';
      setText('jobIdStatus', `job_id：${job.job_id || '无'}`);
      const consoleEl = $('consoleOutput');
      consoleEl.textContent = job.output || job.error || '暂无任务。';
      consoleEl.scrollTop = consoleEl.scrollHeight;
      setButtonsDisabled(status === 'running');
    }

    async function refresh() {
      const data = await api('/api/state');
      fillForm(data.input);
      fillSelects(data);
      renderStages(data.manifest);
      renderArtifacts(data.artifacts);
      setText('inputPath', data.input_path);
      setText('projectDir', data.project_dir);
      const manifestStatus = data.manifest?.status || '未生成';
      setText('manifestStatus', `项目状态：${manifestStatus}`);
      $('manifestStatus').className = manifestStatus === 'completed' ? 'chip ok' : manifestStatus === 'failed' ? 'chip danger' : 'chip warn';
      const settings = data.settings || {};
      setText('keyStatus', `API Key：${settings.api_key_configured ? settings.api_key_masked : '未配置'}`);
      $('keyStatus').className = settings.api_key_configured ? 'chip ok' : 'chip warn';
      setText('modelStatus', `模型：${settings.model || 'gpt-4.1-mini'}`);
      updateJob(data.job);
      const preferred = data.artifacts.find((x) => x.name === state.currentArtifact && x.exists) || data.artifacts.find((x) => x.exists);
      if (preferred) await loadArtifact(preferred.name);
    }

    async function pollJob() {
      const job = await api('/api/job');
      updateJob(job);
      if (job.status === 'running') return;
      clearInterval(state.polling);
      state.polling = null;
      await refresh();
    }

    async function startJob(path, payload = {}) {
      try {
        const job = await api(path, { method: 'POST', body: JSON.stringify(payload) });
        updateJob(job);
        if (!state.polling) state.polling = setInterval(pollJob, 800);
      } catch (err) {
        $('consoleOutput').textContent = err.message;
      }
    }

    async function runGeneration(mode) {
      try {
        if (mode === 'real') {
          const ok = confirm('真实 LLM 模式会消耗 API 额度，并可能运行较长时间。确认继续吗？');
          if (!ok) {
            $('consoleOutput').textContent = '已取消真实 LLM 运行。';
            return;
          }
        }
        await saveInputOrThrow();
        await startJob('/api/run', { mode, debug: $('debug').checked, stop_after: $('stop_after').value, resume_from: $('resume_from').value });
      } catch (err) {
        $('consoleOutput').textContent = err.message;
      }
    }

    $('saveInput').onclick = async () => {
      try {
        await saveInputOrThrow();
        $('consoleOutput').textContent = '设定已保存。';
        await refresh();
      } catch (err) {
        $('consoleOutput').textContent = err.message;
      }
    };
    $('openAppSettings').onclick = () => {
      const target = `/settings${token ? `?token=${encodeURIComponent(token)}` : ''}`;
      window.location.href = target;
    };
    $('openVideoMvp').onclick = () => {
      const target = `/video${token ? `?token=${encodeURIComponent(token)}` : ''}`;
      window.location.href = target;
    };
    $('runMock').onclick = () => runGeneration('mock');
    $('runReal').onclick = () => runGeneration('real');
    $('runValidate').onclick = () => startJob('/api/validate');
    $('runDiagnose').onclick = () => startJob('/api/diagnose');
    $('cancelJob').onclick = () => startJob('/api/cancel');
    $('viewError').onclick = () => loadArtifact('error_report');
    $('viewDiagnostic').onclick = () => loadArtifact('diagnostic');
    document.querySelectorAll('nav button[data-jump]').forEach((btn) => btn.onclick = () => document.getElementById(btn.dataset.jump).scrollIntoView({ behavior: 'smooth', block: 'start' }));
    refresh().catch((err) => $('consoleOutput').textContent = err.message);
  </script>
</body>
</html>
"""

