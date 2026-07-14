from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now
from tools.comfyui_client import ComfyUIClient


ASSET_DIRS = {
    "character_pose": "characters",
    "character_expression": "characters",
    "scene_background": "scenes",
    "prop_item": "props",
    "audio_placeholder": "audio",
}


class AssetGeneratorAgent(VideoBaseAgent):
    agent_name = "AssetGeneratorAgent"
    stage_id = "asset_generation"
    input_files = ["video_mvp/missing_assets.json", "video_mvp/asset_registry.json"]
    output_files = ["video_mvp/generated_assets", "video_mvp/asset_registry.json"]

    def run(self) -> dict[str, Any]:
        missing_assets = self.read_video_json("missing_assets.json")
        registry = self.read_video_json("asset_registry.json")
        existing = {item.get("asset_id"): item for item in registry.get("assets", [])}
        client = ComfyUIClient(mock=True)

        for item in missing_assets.get("missing_assets", []):
            asset_id = item["asset_id"]
            output_rel = self._output_rel_path(item)
            output_path = self.project_dir / output_rel
            client.generate_image(
                item.get("generation_prompt", ""),
                output_path,
                workflow_name="video_mvp_mock_asset",
                params={"asset_id": asset_id, "asset_type": item.get("asset_type")},
            )
            existing[asset_id] = self._registry_record(item, output_rel, existing.get(asset_id))

        registry["project_id"] = missing_assets.get("project_id", PROJECT_ID)
        registry["updated_at"] = utc_now()
        registry["assets"] = sorted(existing.values(), key=lambda asset: asset.get("asset_id", ""))
        self.write_video_json("asset_registry.json", registry)
        return registry

    def _output_rel_path(self, item: dict[str, Any]) -> Path:
        asset_type = item.get("asset_type", "prop_item")
        folder = ASSET_DIRS.get(asset_type, "props")
        filename = f"{item['asset_id']}.json"
        return Path("video_mvp") / "generated_assets" / folder / filename

    def _registry_record(
        self,
        item: dict[str, Any],
        output_rel: Path,
        previous: dict[str, Any] | None,
    ) -> dict[str, Any]:
        now = utc_now()
        version = int(previous.get("version", 0)) + 1 if previous else 1
        record = {
            "asset_id": item["asset_id"],
            "asset_type": item.get("asset_type", "prop_item"),
            "style": "dark_cinematic_animation",
            "status": "generated",
            "quality_score": None,
            "file_path": output_rel.as_posix(),
            "source_prompt": item.get("generation_prompt", ""),
            "version": version,
            "created_at": previous.get("created_at", now) if previous else now,
            "updated_at": now,
        }
        for key in ["character_id", "action", "emotion", "angle", "scene_id", "prop_id", "audio_role", "source_shot_id"]:
            if key in item:
                record[key] = item[key]
        return record
