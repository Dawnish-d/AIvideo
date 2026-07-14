from __future__ import annotations

import re
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent, VideoAgentError
from config import PROJECT_ID
from storage.file_store import utc_now


class VisualPromptBuilderAgent(VideoBaseAgent):
    agent_name = "VisualPromptBuilderAgent"
    stage_id = "visual_prompts"
    input_files = ["video_mvp/shot_table.json", "video_mvp/asset_registry.json"]
    output_files = ["video_mvp/visual_prompts.json"]

    def run(self) -> dict[str, Any]:
        shot_table = self.read_video_json("shot_table.json")
        asset_registry = self.read_video_json("asset_registry.json")
        shots = shot_table.get("shots")
        assets = asset_registry.get("assets")
        if not isinstance(shots, list):
            raise VideoAgentError("shot_table.json must contain a shots array.")
        if not isinstance(assets, list):
            raise VideoAgentError("asset_registry.json must contain an assets array.")

        prompts = {
            "project_id": PROJECT_ID,
            "chapter_id": str(shot_table.get("chapter_id") or asset_registry.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "source_files": ["video_mvp/shot_table.json", "video_mvp/asset_registry.json"],
            "character_prompts": [],
            "scene_prompts": [],
            "prop_prompts": [],
        }
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            asset_type = asset.get("asset_type")
            if asset_type == "character":
                prompts["character_prompts"].append(self._prompt(asset, "character", shots))
            elif asset_type == "scene":
                prompts["scene_prompts"].append(self._prompt(asset, "scene", shots))
            elif asset_type == "prop":
                prompts["prop_prompts"].append(self._prompt(asset, "prop", shots))

        prompts["prompt_count"] = (
            len(prompts["character_prompts"])
            + len(prompts["scene_prompts"])
            + len(prompts["prop_prompts"])
        )
        self.write_video_json("visual_prompts.json", prompts)
        return prompts

    def _prompt(self, asset: dict[str, Any], prompt_type: str, shots: list[Any]) -> dict[str, Any]:
        asset_id = self._text(asset.get("asset_id"), 100)
        name = self._text(asset.get("name") or asset_id, 100)
        description = self._text(asset.get("description"), 500)
        source_shot_ids = self._source_shot_ids(asset_id, shots)
        return {
            "prompt_id": f"prompt_{asset_id}",
            "asset_id": asset_id,
            "asset_type": prompt_type,
            "name": name,
            "chinese_description": self._chinese_description(prompt_type, name, description, source_shot_ids),
            "english_prompt": self._english_prompt(prompt_type, name, description),
            "source_shot_ids": source_shot_ids,
        }

    def _source_shot_ids(self, asset_id: str, shots: list[Any]) -> list[str]:
        result = []
        for shot in shots:
            if not isinstance(shot, dict):
                continue
            required_assets = shot.get("required_assets")
            if not isinstance(required_assets, list):
                continue
            if asset_id in [str(item) for item in required_assets]:
                result.append(str(shot.get("shot_id") or ""))
        return [item for item in result if item]

    def _chinese_description(
        self,
        prompt_type: str,
        name: str,
        description: str,
        source_shot_ids: list[str],
    ) -> str:
        type_name = {
            "character": "角色",
            "scene": "场景",
            "prop": "道具",
        }.get(prompt_type, "视觉")
        shots = f"关联镜头：{', '.join(source_shot_ids)}。" if source_shot_ids else "暂无直接关联镜头。"
        return self._text(f"{type_name}资产 {name}。{description} {shots}", 700)

    def _english_prompt(self, prompt_type: str, name: str, description: str) -> str:
        if prompt_type == "character":
            subject = f"character design sheet for {name}"
            detail = "consistent face, clear silhouette, expressive pose, cinematic novel adaptation"
        elif prompt_type == "scene":
            subject = f"cinematic background environment for {name}"
            detail = "wide establishing composition, layered depth, atmospheric lighting, no text"
        else:
            subject = f"isolated prop concept art for {name}"
            detail = "clear object design, readable shape, neutral background, production asset"
        return self._text(
            (
                f"{subject}, based on this asset brief: {description}. "
                f"{detail}, vertical 9:16, high detail, clean production concept art."
            ),
            900,
        )

    def _text(self, value: Any, limit: int) -> str:
        text = str(value or "").strip().replace("\n", " ")
        text = re.sub(r"\s+", " ", text)
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."
