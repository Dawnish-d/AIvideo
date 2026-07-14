from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent, VideoAgentError
from config import get_image_backend, get_image_model, get_image_output_format
from storage.file_store import ensure_dir, utc_now
from tools.comfyui_client import ComfyUIClient


ASSET_IMAGE_DIRS = {
    "character": "characters",
    "scene": "scenes",
    "prop": "props",
}
DEFAULT_IMAGE_WIDTH = 768
DEFAULT_IMAGE_HEIGHT = 1344
DEFAULT_STEPS = 20
DEFAULT_CFG = 7.0

RESERVED_WINDOWS_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


class AssetImageGeneratorAgent(VideoBaseAgent):
    agent_name = "AssetImageGeneratorAgent"
    stage_id = "asset_image_generation"
    input_files = ["video_mvp/visual_prompts.json", "video_mvp/asset_registry.json"]
    output_files = ["video_mvp/generated_assets", "video_mvp/asset_registry.json"]

    def __init__(
        self,
        project_dir: str | Path,
        video_dir: str | Path | None = None,
        use_mock: bool = True,
        image_backend: str | None = None,
        image_output_format: str | None = None,
        image_model: str | None = None,
        comfyui_base_url: str | None = None,
    ) -> None:
        super().__init__(project_dir, video_dir, use_mock)
        self.image_backend = image_backend or ("mock" if use_mock else get_image_backend())
        self.image_output_format = image_output_format or get_image_output_format()
        self.image_model = image_model or get_image_model()
        self.client = ComfyUIClient(base_url=comfyui_base_url, backend=self.image_backend)

    def run(
        self,
        asset_id: str | None = None,
        asset_type: str | None = None,
        limit: int | None = None,
        shot_id: str | None = None,
    ) -> dict[str, Any]:
        visual_prompts = self.read_video_json("visual_prompts.json")
        registry = self.read_video_json("asset_registry.json")
        assets = registry.get("assets")
        if not isinstance(assets, list):
            raise VideoAgentError("asset_registry.json must contain an assets array.")

        selected_assets = self._select_assets(assets, asset_id, asset_type, limit, shot_id)
        prompt_by_asset_id = self._prompt_by_asset_id(visual_prompts)
        self._ensure_output_dirs()
        summary = {
            "total_assets": len(selected_assets),
            "generated": 0,
            "failed": 0,
            "skipped": 0,
            "backend": self.image_backend,
        }

        if self.image_backend == "comfyui":
            health = self.client.health_check()
            if not health["ok"]:
                error_message = (
                    "ComfyUI is not reachable. Please run `python main.py --check-comfyui` first. "
                    f"base_url={health['base_url']}; status={health['status']}; "
                    f"reason={health['error_message']}"
                )
                self._mark_all_images_failed(selected_assets, prompt_by_asset_id, error_message, summary)
                registry["updated_at"] = utc_now()
                registry["image_generation"] = summary
                self.write_video_json("asset_registry.json", registry)
                return {"asset_registry": registry, "summary": summary}

        for asset in selected_assets:
            if not isinstance(asset, dict):
                continue
            asset_type = str(asset.get("asset_type") or "").strip()
            asset_id = str(asset.get("asset_id") or "").strip()
            if not asset_id:
                continue

            if asset_type not in ASSET_IMAGE_DIRS:
                self._mark_skipped(asset, "This asset type is not handled by the image generation layer.")
                summary["skipped"] += 1
                continue

            prompt = prompt_by_asset_id.get(asset_id) or self._fallback_prompt(asset)
            output_path = self._output_path(asset_id, asset_type)
            generation_params = self._generation_params(asset_id, prompt, asset_type)
            try:
                generated_path = self.client.generate_image(
                    prompt,
                    output_path,
                    workflow_name=str(generation_params["workflow_name"]),
                    params={"asset_id": asset_id, "asset_type": asset_type, "image_model": self.image_model, **generation_params},
                )
                self._mark_generated(asset, generated_path, prompt, generation_params)
                summary["generated"] += 1
            except Exception as exc:
                self._mark_failed(asset, prompt, f"{type(exc).__name__}: {exc}", generation_params)
                summary["failed"] += 1

        registry["updated_at"] = utc_now()
        registry["image_generation"] = summary
        self.write_video_json("asset_registry.json", registry)
        return {"asset_registry": registry, "summary": summary}

    def _select_assets(
        self,
        assets: list[Any],
        asset_id: str | None,
        asset_type: str | None,
        limit: int | None,
        shot_id: str | None,
    ) -> list[Any]:
        if limit is not None and limit <= 0:
            raise VideoAgentError("--limit must be a positive integer.")
        asset_id = (asset_id or "").strip() or None
        asset_type = (asset_type or "").strip() or None
        shot_id = (shot_id or "").strip() or None
        required_asset_ids = self._required_asset_ids(shot_id) if shot_id else None
        id_matches = [item for item in assets if isinstance(item, dict) and item.get("asset_id") == asset_id] if asset_id else []
        if asset_id and not id_matches:
            raise VideoAgentError(f"Asset ID not found: {asset_id}")
        if asset_id and required_asset_ids is not None and asset_id not in required_asset_ids:
            raise VideoAgentError(f"Asset ID {asset_id} does not belong to shot {shot_id}.")
        if asset_id and asset_type and all(item.get("asset_type") != asset_type for item in id_matches):
            raise VideoAgentError(f"Asset ID {asset_id} does not match asset type {asset_type}.")
        selected = [
            item
            for item in assets
            if isinstance(item, dict)
            and (asset_id is None or item.get("asset_id") == asset_id)
            and (asset_type is None or item.get("asset_type") == asset_type)
            and (required_asset_ids is None or item.get("asset_id") in required_asset_ids)
        ]
        return selected[:limit] if limit is not None else selected

    def _required_asset_ids(self, shot_id: str) -> set[str]:
        shot_table = self.read_video_json("shot_table.json")
        shots = shot_table.get("shots") if isinstance(shot_table, dict) else None
        if not isinstance(shots, list):
            raise VideoAgentError("shot_table.json must contain a shots array.")
        for shot in shots:
            if isinstance(shot, dict) and shot.get("shot_id") == shot_id:
                required = shot.get("required_assets")
                if not isinstance(required, list):
                    raise VideoAgentError(f"Shot {shot_id} must contain a required_assets array.")
                return {str(item) for item in required if str(item).strip()}
        raise VideoAgentError(f"Shot ID not found: {shot_id}")

    def _mark_all_images_failed(
        self,
        assets: list[Any],
        prompt_by_asset_id: dict[str, str],
        error_message: str,
        summary: dict[str, Any],
    ) -> None:
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            asset_type = str(asset.get("asset_type") or "").strip()
            asset_id = str(asset.get("asset_id") or "").strip()
            if not asset_id:
                continue
            if asset_type not in ASSET_IMAGE_DIRS:
                self._mark_skipped(asset, "This asset type is not handled by the image generation layer.")
                summary["skipped"] += 1
                continue
            prompt = prompt_by_asset_id.get(asset_id) or self._fallback_prompt(asset)
            self._mark_failed(asset, prompt, error_message, self._generation_params(asset_id, prompt, asset_type))
            summary["failed"] += 1

    def _ensure_output_dirs(self) -> None:
        for folder in ASSET_IMAGE_DIRS.values():
            ensure_dir(self.video_dir / "generated_assets" / folder)

    def _prompt_by_asset_id(self, visual_prompts: Any) -> dict[str, str]:
        if not isinstance(visual_prompts, dict):
            raise VideoAgentError("visual_prompts.json must contain a JSON object.")

        result: dict[str, str] = {}
        for group_name in ["character_prompts", "scene_prompts", "prop_prompts"]:
            group = visual_prompts.get(group_name)
            if not isinstance(group, list):
                continue
            for item in group:
                if not isinstance(item, dict):
                    continue
                asset_id = str(item.get("asset_id") or "").strip()
                if not asset_id:
                    continue
                prompt = self._prompt_text(item)
                if prompt:
                    result[asset_id] = prompt
        return result

    def _prompt_text(self, item: dict[str, Any]) -> str:
        parts = [
            str(item.get("english_prompt") or "").strip(),
            str(item.get("chinese_description") or "").strip(),
        ]
        return "\n".join(part for part in parts if part)

    def _fallback_prompt(self, asset: dict[str, Any]) -> str:
        name = str(asset.get("name") or asset.get("asset_id") or "").strip()
        description = str(asset.get("description") or "").strip()
        asset_type = str(asset.get("asset_type") or "asset").strip()
        return f"{asset_type} asset {name}. {description}".strip()

    def _output_path(self, asset_id: str, asset_type: str) -> Path:
        folder = ASSET_IMAGE_DIRS[asset_type]
        filename = f"{self._safe_filename(asset_id)}.{self.image_output_format}"
        return self.video_dir / "generated_assets" / folder / filename

    def _workflow_name(self, asset_type: str) -> str:
        if self.image_backend == "comfyui":
            return "basic_txt2img"
        return f"{asset_type}_image"

    def _generation_params(self, asset_id: str, prompt: str, asset_type: str) -> dict[str, Any]:
        if self.image_backend == "mock":
            return {
                "backend": "mock",
                "seed": None,
                "width": DEFAULT_IMAGE_WIDTH,
                "height": DEFAULT_IMAGE_HEIGHT,
                "steps": None,
                "cfg": None,
                "sampler_name": None,
                "scheduler": None,
                "workflow_name": "mock_image_generator",
                "workflow_version": "v1",
                "checkpoint": "mock",
            }
        seed_source = f"{asset_id}|{asset_type}|{prompt}".encode("utf-8")
        seed = int.from_bytes(hashlib.sha256(seed_source).digest()[:8], "big") % 1_000_000_000_000_000
        return {
            "backend": "comfyui",
            "seed": seed,
            "width": DEFAULT_IMAGE_WIDTH,
            "height": DEFAULT_IMAGE_HEIGHT,
            "steps": DEFAULT_STEPS,
            "cfg": DEFAULT_CFG,
            "sampler_name": "euler",
            "scheduler": "normal",
            "workflow_name": "basic_txt2img",
            "workflow_version": "v1",
            "checkpoint": self.image_model,
        }

    def _mark_generated(
        self,
        asset: dict[str, Any],
        generated_path: Path,
        prompt: str,
        generation_params: dict[str, Any],
    ) -> None:
        asset["status"] = "generated"
        asset["file_path"] = self.project_relative(generated_path)
        asset["generation_backend"] = self.image_backend
        asset["generation_prompt"] = prompt
        asset["generation_params"] = generation_params
        asset["generated_at"] = utc_now()
        asset["error_message"] = ""

    def _mark_failed(
        self,
        asset: dict[str, Any],
        prompt: str,
        error_message: str,
        generation_params: dict[str, Any],
    ) -> None:
        asset["status"] = "failed"
        asset["file_path"] = ""
        asset["generation_backend"] = self.image_backend
        asset["generation_prompt"] = prompt
        asset["generation_params"] = generation_params
        asset["generated_at"] = utc_now()
        asset["error_message"] = error_message

    def _mark_skipped(self, asset: dict[str, Any], reason: str) -> None:
        asset["status"] = "skipped"
        asset["file_path"] = ""
        asset["generation_backend"] = "none"
        asset["generation_prompt"] = ""
        asset["generation_params"] = {
            "backend": "none",
            "seed": None,
            "width": None,
            "height": None,
            "workflow_name": "not_applicable",
            "workflow_version": "v1",
            "checkpoint": "none",
        }
        asset["generated_at"] = utc_now()
        asset["error_message"] = reason

    def _safe_filename(self, value: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
        safe = safe.strip(" ._")
        if not safe:
            safe = "asset"
        if safe.upper() in RESERVED_WINDOWS_NAMES:
            safe = f"asset_{safe}"
        return safe[:120]
