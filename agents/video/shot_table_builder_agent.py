from __future__ import annotations

import re
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent, VideoAgentError
from config import PROJECT_ID
from storage.file_store import utc_now


class ShotTableBuilderAgent(VideoBaseAgent):
    agent_name = "ShotTableBuilderAgent"
    stage_id = "shot_table"
    input_files = ["chapters/chapter_001/adaptation_scene.json"]
    output_files = ["video_mvp/shot_table.json"]

    def run(self) -> dict[str, Any]:
        adaptation_scene = self.read_project_json("chapters/chapter_001/adaptation_scene.json")
        source_scenes = adaptation_scene.get("adaptation_scenes")
        if not isinstance(source_scenes, list) or not source_scenes:
            raise VideoAgentError("adaptation_scene.json must contain a non-empty adaptation_scenes array.")

        shots = [self._build_shot(index + 1, scene) for index, scene in enumerate(source_scenes)]
        shot_table = {
            "project_id": PROJECT_ID,
            "chapter_id": str(adaptation_scene.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "source_file": "chapters/chapter_001/adaptation_scene.json",
            "shot_count": len(shots),
            "shots": shots,
        }
        self.write_video_json("shot_table.json", shot_table)
        return shot_table

    def _build_shot(self, index: int, scene: Any) -> dict[str, Any]:
        if not isinstance(scene, dict):
            raise VideoAgentError(f"adaptation_scenes[{index - 1}] must be an object.")

        scene_id = self._text(scene.get("scene_id") or f"scene_{index:03d}", 80)
        assets = self._string_list(scene.get("assets"))
        props = [asset for asset in assets if asset.startswith("prop_")]
        required_assets = self._dedupe(
            [
                *self._string_list(scene.get("characters")),
                *assets,
            ]
        )
        if not required_assets:
            required_assets = self._dedupe([scene_id, *props])

        return {
            "shot_id": f"shot_{index:03d}",
            "scene_id": scene_id,
            "duration_sec": self._duration_seconds(scene.get("duration_estimate")),
            "location": self._text(scene.get("location"), 160),
            "characters": self._string_list(scene.get("characters")),
            "action": self._text(scene.get("action"), 360),
            "emotion": self._text(scene.get("emotion"), 160),
            "props": props,
            "camera": self._text(scene.get("camera"), 220),
            "voiceover": self._voiceover(scene),
            "required_assets": required_assets,
        }

    def _duration_seconds(self, value: Any) -> int:
        text = str(value or "").strip().lower()
        match = re.search(r"\d+", text)
        if match:
            return max(1, min(30, int(match.group(0))))
        if any(token in text for token in ["long", "长", "闀"]):
            return 8
        if any(token in text for token in ["medium", "中"]):
            return 6
        return 4

    def _voiceover(self, scene: dict[str, Any]) -> str:
        action = self._text(scene.get("action"), 220)
        if action:
            return action
        return self._text(scene.get("dialogue"), 220)

    def _string_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [self._text(item, 120) for item in value if self._text(item, 120)]

    def _text(self, value: Any, limit: int) -> str:
        text = str(value or "").strip().replace("\n", " ")
        text = re.sub(r"\s+", " ", text)
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."

    def _dedupe(self, values: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            if value and value not in seen:
                seen.add(value)
                result.append(value)
        return result
