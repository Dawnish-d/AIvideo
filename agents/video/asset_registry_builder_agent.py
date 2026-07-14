from __future__ import annotations

import re
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent, VideoAgentError
from config import PROJECT_ID
from storage.file_store import utc_now


class AssetRegistryBuilderAgent(VideoBaseAgent):
    agent_name = "AssetRegistryBuilderAgent"
    stage_id = "asset_registry"
    input_files = ["adaptation/asset_requirements.json"]
    output_files = ["video_mvp/asset_registry.json"]

    def run(self) -> dict[str, Any]:
        asset_requirements = self.read_project_json("adaptation/asset_requirements.json")
        groups = asset_requirements.get("required_assets")
        if not isinstance(groups, dict):
            raise VideoAgentError("asset_requirements.json must contain a required_assets object.")

        created_at = utc_now()
        assets = [
            *self._character_assets(groups.get("characters"), created_at),
            *self._scene_assets(groups.get("scenes"), created_at),
            *self._prop_assets(groups.get("props"), created_at),
            *self._audio_assets(groups.get("audio"), created_at),
        ]
        registry = {
            "project_id": PROJECT_ID,
            "chapter_id": str(asset_requirements.get("chapter_id") or "chapter_001"),
            "created_at": created_at,
            "source_file": "adaptation/asset_requirements.json",
            "asset_count": len(assets),
            "assets": assets,
        }
        self.write_video_json("asset_registry.json", registry)
        return registry

    def _character_assets(self, items: Any, created_at: str) -> list[dict[str, Any]]:
        assets = []
        for item in self._objects(items):
            character_id = self._text(item.get("character_id") or f"character_{len(assets) + 1:03d}", 80)
            description = self._join_description(
                "角色资产",
                item.get("poses"),
                item.get("expressions"),
            )
            assets.append(
                self._asset(
                    asset_id=character_id,
                    asset_type="character",
                    name=character_id,
                    description=description,
                    priority=item.get("priority"),
                    source="asset_requirements.required_assets.characters",
                    reusable=True,
                    created_at=created_at,
                )
            )
        return assets

    def _scene_assets(self, items: Any, created_at: str) -> list[dict[str, Any]]:
        assets = []
        for item in self._objects(items):
            scene_id = self._text(item.get("scene_id") or f"scene_{len(assets) + 1:03d}", 80)
            assets.append(
                self._asset(
                    asset_id=scene_id,
                    asset_type="scene",
                    name=scene_id,
                    description=self._text(item.get("description"), 500),
                    priority=item.get("priority"),
                    source="asset_requirements.required_assets.scenes",
                    reusable=True,
                    created_at=created_at,
                )
            )
        return assets

    def _prop_assets(self, items: Any, created_at: str) -> list[dict[str, Any]]:
        assets = []
        for item in self._objects(items):
            prop_id = self._text(item.get("prop_id") or f"prop_{len(assets) + 1:03d}", 80)
            assets.append(
                self._asset(
                    asset_id=prop_id,
                    asset_type="prop",
                    name=prop_id,
                    description=self._text(item.get("description"), 500),
                    priority=item.get("priority"),
                    source="asset_requirements.required_assets.props",
                    reusable=True,
                    created_at=created_at,
                )
            )
        return assets

    def _audio_assets(self, items: Any, created_at: str) -> list[dict[str, Any]]:
        assets = []
        for index, item in enumerate(self._objects(items), start=1):
            audio_type = self._text(item.get("type") or f"audio_{index:03d}", 100)
            assets.append(
                self._asset(
                    asset_id=f"audio_{index:03d}",
                    asset_type="audio",
                    name=audio_type,
                    description=self._text(item.get("description"), 500),
                    priority=item.get("priority"),
                    source="asset_requirements.required_assets.audio",
                    reusable=False,
                    created_at=created_at,
                )
            )
        return assets

    def _asset(
        self,
        *,
        asset_id: str,
        asset_type: str,
        name: str,
        description: str,
        priority: Any,
        source: str,
        reusable: bool,
        created_at: str,
    ) -> dict[str, Any]:
        return {
            "asset_id": asset_id,
            "asset_type": asset_type,
            "name": name,
            "description": description,
            "priority": self._priority(priority),
            "status": "pending",
            "file_path": "",
            "source": source,
            "reusable": reusable,
            "created_at": created_at,
        }

    def _objects(self, value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, dict)]

    def _join_description(self, prefix: str, poses: Any, expressions: Any) -> str:
        parts = [prefix]
        pose_text = self._list_text(poses)
        expression_text = self._list_text(expressions)
        if pose_text:
            parts.append(f"poses: {pose_text}")
        if expression_text:
            parts.append(f"expressions: {expression_text}")
        return self._text("; ".join(parts), 500)

    def _list_text(self, value: Any) -> str:
        if not isinstance(value, list):
            return ""
        return self._text(", ".join(str(item).strip() for item in value if str(item).strip()), 420)

    def _priority(self, value: Any) -> str:
        priority = str(value or "medium").strip().lower()
        return priority if priority in {"high", "medium", "low"} else "medium"

    def _text(self, value: Any, limit: int) -> str:
        text = str(value or "").strip().replace("\n", " ")
        text = re.sub(r"\s+", " ", text)
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."
