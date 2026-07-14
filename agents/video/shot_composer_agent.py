from __future__ import annotations

from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import write_json, utc_now


class ShotComposerAgent(VideoBaseAgent):
    agent_name = "ShotComposerAgent"
    stage_id = "shot_composition"
    input_files = ["video_mvp/shot_plan.json", "video_mvp/asset_registry.json"]
    output_files = ["video_mvp/composition_plan.json", "video_mvp/shot_previews"]

    def run(self) -> dict[str, Any]:
        shot_plan = self.read_video_json("shot_plan.json")
        registry = self.read_video_json("asset_registry.json")
        registry_by_id = {item.get("asset_id"): item for item in registry.get("assets", [])}
        composed_shots = [self._compose_shot(shot, registry_by_id) for shot in shot_plan.get("shots", [])]
        composition_plan = {
            "project_id": shot_plan.get("project_id", PROJECT_ID),
            "chapter_id": shot_plan.get("chapter_id", "chapter_001"),
            "created_at": utc_now(),
            "aspect_ratio": shot_plan.get("aspect_ratio", "9:16"),
            "resolution": "1080x1920",
            "shots": composed_shots,
        }
        self.write_video_json("composition_plan.json", composition_plan)
        return composition_plan

    def _compose_shot(self, shot: dict[str, Any], registry_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
        shot_id = shot["shot_id"]
        required_assets = shot.get("required_assets", [])
        layers = []

        background_id = self._first_asset(required_assets, registry_by_id, "scene_background")
        if background_id:
            layers.append(
                {
                    "layer_id": "bg_001",
                    "asset_id": background_id,
                    "type": "background",
                    "z_index": 0,
                    "position": {"x": 0, "y": 0},
                    "scale": 1.0,
                }
            )

        for index, asset_id in enumerate(self._assets_by_type(required_assets, registry_by_id, "character_pose"), start=1):
            layers.append(
                {
                    "layer_id": f"char_{index:03d}",
                    "asset_id": asset_id,
                    "type": "character",
                    "z_index": 10 + index,
                    "position": {"x": 540, "y": 1200},
                    "scale": 0.82,
                }
            )

        for index, asset_id in enumerate(self._assets_by_type(required_assets, registry_by_id, "prop_item"), start=1):
            layers.append(
                {
                    "layer_id": f"prop_{index:03d}",
                    "asset_id": asset_id,
                    "type": "prop",
                    "z_index": 30 + index,
                    "position": {"x": 540, "y": 1500 - (index * 120)},
                    "scale": 0.55,
                }
            )

        audio_assets = self._assets_by_type(required_assets, registry_by_id, "audio_placeholder")
        movement = shot.get("camera", {}).get("movement", "static")
        dialogue_text = self._dialogue_text(shot.get("dialogue", []))
        preview_file = f"video_mvp/shot_previews/{shot_id}_preview.json"
        composed = {
            "shot_id": shot_id,
            "duration_sec": shot.get("duration_sec", 4),
            "layers": layers,
            "camera_motion": {
                "type": movement,
                "start_scale": 1.0,
                "end_scale": 1.08 if movement != "static" else 1.0,
            },
            "voiceover": shot.get("voiceover", ""),
            "subtitle": dialogue_text or shot.get("voiceover", ""),
            "audio_assets": audio_assets,
            "preview_file": preview_file,
        }
        write_json(
            self.project_dir / preview_file,
            {
                "mock_preview": True,
                "shot_id": shot_id,
                "duration_sec": composed["duration_sec"],
                "layers": layers,
                "camera_motion": composed["camera_motion"],
                "voiceover": composed["voiceover"],
                "subtitle": composed["subtitle"],
                "audio_assets": audio_assets,
            },
        )
        return composed

    def _assets_by_type(
        self,
        asset_ids: list[str],
        registry_by_id: dict[str, dict[str, Any]],
        asset_type: str,
    ) -> list[str]:
        return [
            asset_id
            for asset_id in asset_ids
            if registry_by_id.get(asset_id, {}).get("asset_type") == asset_type
        ]

    def _first_asset(
        self,
        asset_ids: list[str],
        registry_by_id: dict[str, dict[str, Any]],
        asset_type: str,
    ) -> str | None:
        assets = self._assets_by_type(asset_ids, registry_by_id, asset_type)
        return assets[0] if assets else None

    def _dialogue_text(self, dialogue: Any) -> str:
        if not dialogue:
            return ""
        if isinstance(dialogue, list):
            parts = []
            for item in dialogue:
                if isinstance(item, dict):
                    parts.append(str(item.get("text", "")))
                else:
                    parts.append(str(item))
            return " / ".join(part for part in parts if part)
        return str(dialogue)

