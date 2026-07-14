from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now


ASSET_TYPES = {
    "character": "character_pose",
    "scene": "scene_background",
    "prop": "prop_item",
    "audio": "audio_placeholder",
}


class AssetSelectorAgent(VideoBaseAgent):
    agent_name = "AssetSelectorAgent"
    stage_id = "asset_selection"
    input_files = ["video_mvp/shot_plan.json", "video_mvp/asset_registry.json"]
    output_files = ["video_mvp/asset_registry.json", "video_mvp/missing_assets.json"]

    def run(self) -> dict[str, Any]:
        shot_plan = self.read_video_json("shot_plan.json")
        registry = self._load_registry(shot_plan)
        existing = {item.get("asset_id"): item for item in registry.get("assets", [])}
        missing_by_id: dict[str, dict[str, Any]] = {}

        for shot in shot_plan.get("shots", []):
            for asset_id in shot.get("required_assets", []):
                if self._asset_available(existing.get(asset_id)):
                    continue
                missing_by_id.setdefault(asset_id, self._missing_asset(asset_id, shot))

        missing_assets = {
            "project_id": shot_plan.get("project_id", PROJECT_ID),
            "chapter_id": shot_plan.get("chapter_id", "chapter_001"),
            "created_at": utc_now(),
            "missing_assets": list(missing_by_id.values()),
        }
        if not self.use_mock and missing_assets["missing_assets"]:
            missing_assets = self._optimize_generation_prompts(missing_assets, shot_plan)
        registry["project_id"] = shot_plan.get("project_id", PROJECT_ID)
        registry["updated_at"] = utc_now()
        registry.setdefault("assets", [])

        self.write_video_json("asset_registry.json", registry)
        self.write_video_json("missing_assets.json", missing_assets)
        return missing_assets

    def _optimize_generation_prompts(
        self,
        missing_assets: dict[str, Any],
        shot_plan: dict[str, Any],
    ) -> dict[str, Any]:
        system_prompt = self.prompt_text("video_asset_prompt_optimizer_prompt.md")
        user_prompt = "\n".join(
            [
                "Improve only the generation_prompt fields in missing_assets.json.",
                "Return exactly one JSON object matching missing_assets.schema.json.",
                "Do not add, remove, rename, or reorder assets.",
                "Do not change asset_id, asset_type, character_id, scene_id, prop_id, audio_role, priority, or source_shot_id.",
                "Prompts should be concise, concrete, English-friendly, and suitable for future image/audio generation.",
                "",
                "--- shot_plan.json ---",
                json.dumps(shot_plan, ensure_ascii=False, indent=2),
                "--- missing_assets.json ---",
                json.dumps(missing_assets, ensure_ascii=False, indent=2),
            ]
        )
        optimized = self.call_llm_json_with_schema(system_prompt, user_prompt, "missing_assets.schema.json")
        optimized_by_id = {
            item.get("asset_id"): item.get("generation_prompt")
            for item in optimized.get("missing_assets", [])
            if item.get("asset_id") and item.get("generation_prompt")
        }
        safe_items = []
        for item in missing_assets.get("missing_assets", []):
            merged = dict(item)
            prompt = optimized_by_id.get(item.get("asset_id"))
            if prompt:
                merged["generation_prompt"] = str(prompt)
            safe_items.append(merged)
        return {
            "project_id": missing_assets.get("project_id", PROJECT_ID),
            "chapter_id": missing_assets.get("chapter_id", "chapter_001"),
            "created_at": utc_now(),
            "missing_assets": safe_items,
        }

    def _load_registry(self, shot_plan: dict[str, Any]) -> dict[str, Any]:
        path = self.video_path("asset_registry.json")
        if path.exists():
            return self.read_video_json("asset_registry.json")
        return {
            "project_id": shot_plan.get("project_id", PROJECT_ID),
            "version": 1,
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "assets": [],
        }

    def _asset_available(self, record: dict[str, Any] | None) -> bool:
        if not record or record.get("status") != "generated":
            return False
        file_path = record.get("file_path")
        if not file_path:
            return False
        target = Path(file_path)
        if not target.is_absolute():
            target = self.project_dir / target
        return target.exists()

    def _missing_asset(self, asset_id: str, shot: dict[str, Any]) -> dict[str, Any]:
        asset_type = self._asset_type(asset_id)
        item: dict[str, Any] = {
            "asset_id": asset_id,
            "asset_type": asset_type,
            "priority": "high" if asset_type != "audio_placeholder" else "medium",
            "generation_prompt": self._generation_prompt(asset_id, asset_type, shot),
            "source_shot_id": shot.get("shot_id"),
        }
        if asset_type in {"character_pose", "character_expression"}:
            item.update(self._character_metadata(asset_id))
        elif asset_type == "scene_background":
            item["scene_id"] = asset_id.removeprefix("scene_").removesuffix("_background")
        elif asset_type == "prop_item":
            item["prop_id"] = asset_id.removesuffix("_item")
        elif asset_type == "audio_placeholder":
            item["audio_role"] = "voiceover"
        return item

    def _asset_type(self, asset_id: str) -> str:
        if asset_id.startswith("character_"):
            return ASSET_TYPES["character"]
        if asset_id.startswith("scene_"):
            return ASSET_TYPES["scene"]
        if asset_id.startswith("prop_"):
            return ASSET_TYPES["prop"]
        if asset_id.startswith("audio_"):
            return ASSET_TYPES["audio"]
        return "prop_item"

    def _character_metadata(self, asset_id: str) -> dict[str, Any]:
        parts = asset_id.split("_")
        character_id = "_".join(parts[:2]) if len(parts) >= 2 else "character_001"
        action = parts[2] if len(parts) >= 3 else "standing"
        emotion = parts[-1] if len(parts) >= 4 else "neutral"
        angle = "3/4_front" if "3q_front" in asset_id else "front"
        return {
            "character_id": character_id,
            "action": action,
            "emotion": emotion,
            "angle": angle,
        }

    def _generation_prompt(self, asset_id: str, asset_type: str, shot: dict[str, Any]) -> str:
        scene = shot.get("scene", {})
        return (
            f"Create {asset_type} asset {asset_id}. "
            f"Shot goal: {shot.get('visual_goal', '')}. "
            f"Location: {scene.get('location', '')}. "
            "Style: dark cinematic animation, vertical 9:16 video asset."
        )
