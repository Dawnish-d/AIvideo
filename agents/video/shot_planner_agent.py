from __future__ import annotations

import json
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent, VideoAgentError
from config import PROJECT_ID
from storage.file_store import utc_now


SHOT_PATTERNS = [
    {
        "pose": "kneeling",
        "action": "wake_up",
        "emotion": "confused",
        "shot_size": "medium",
        "movement": "slow_push_in",
    },
    {
        "pose": "running",
        "action": "look_back",
        "emotion": "tense",
        "shot_size": "medium_full",
        "movement": "handheld_follow",
    },
    {
        "pose": "standing",
        "action": "make_decision",
        "emotion": "determined",
        "shot_size": "medium",
        "movement": "slow_push_in",
    },
    {
        "pose": "crouching",
        "action": "sense_danger",
        "emotion": "focused",
        "shot_size": "close_up",
        "movement": "subtle_dolly",
    },
    {
        "pose": "standing",
        "action": "look_to_sea",
        "emotion": "tired",
        "shot_size": "wide",
        "movement": "slow_pull_back",
    },
]


class ShotPlannerAgent(VideoBaseAgent):
    agent_name = "ShotPlannerAgent"
    stage_id = "shot_planning"
    input_files = [
        "chapters/chapter_001/adaptation_scene.json",
        "adaptation/asset_requirements.json",
        "story_bible.json",
        "characters/character_001.json",
    ]
    output_files = ["video_mvp/shot_plan.json"]

    def run(self) -> dict[str, Any]:
        adaptation_scene = self.read_project_json("chapters/chapter_001/adaptation_scene.json")
        asset_requirements = self.read_project_json("adaptation/asset_requirements.json")
        story_bible = self.read_project_json("story_bible.json")
        character = self.read_project_json("characters/character_001.json")

        if not self.use_mock:
            shot_plan = self._run_llm(adaptation_scene, asset_requirements, story_bible, character)
            self.write_video_json("shot_plan.json", shot_plan)
            return shot_plan

        shot_plan = self._run_mock(adaptation_scene, asset_requirements, story_bible, character)
        self.write_video_json("shot_plan.json", shot_plan)
        return shot_plan

    def _run_llm(
        self,
        adaptation_scene: dict[str, Any],
        asset_requirements: dict[str, Any],
        story_bible: dict[str, Any],
        character: dict[str, Any],
    ) -> dict[str, Any]:
        system_prompt = self.prompt_text("video_shot_planner_prompt.md")
        user_prompt = "\n".join(
            [
                "Create video_mvp/shot_plan.json from these upstream JSON files.",
                "Hard constraints:",
                "- Return exactly one JSON object matching shot_plan.schema.json.",
                "- Generate 3 to 5 shots only.",
                "- Each shot duration_sec must be 3, 4, or 5.",
                "- Use vertical aspect_ratio 9:16 for every shot camera.",
                "- Keep actions simple and asset-friendly.",
                "- Avoid complex fighting, precise multi-character interaction, or huge crowd scenes.",
                "- Every required_assets item must be a stable ASCII id.",
                "- Character pose asset ids should look like character_001_standing_3q_front_alert.",
                "- Scene background ids should look like scene_c001_s001_background.",
                "- Prop ids should look like prop_black_flag_item or prop_001_item.",
                "- Voiceover placeholder ids should look like audio_shot_001_voiceover.",
                "",
                "--- adaptation_scene.json ---",
                json.dumps(adaptation_scene, ensure_ascii=False, indent=2),
                "--- asset_requirements.json ---",
                json.dumps(asset_requirements, ensure_ascii=False, indent=2),
                "--- story_bible.json ---",
                json.dumps(story_bible, ensure_ascii=False, indent=2),
                "--- characters/character_001.json ---",
                json.dumps(character, ensure_ascii=False, indent=2),
            ]
        )
        shot_plan = self.call_llm_json_with_schema(system_prompt, user_prompt, "shot_plan.schema.json")
        return self._normalize_llm_shot_plan(shot_plan, adaptation_scene, asset_requirements, character)

    def _run_mock(
        self,
        adaptation_scene: dict[str, Any],
        asset_requirements: dict[str, Any],
        story_bible: dict[str, Any],
        character: dict[str, Any],
    ) -> dict[str, Any]:
        source_scenes = adaptation_scene.get("adaptation_scenes") or []
        if not source_scenes:
            raise VideoAgentError("adaptation_scene.json has no adaptation_scenes.")

        selected_scenes = source_scenes[: min(4, len(source_scenes))]
        shots = [
            self._build_shot(index + 1, scene, asset_requirements, story_bible, character)
            for index, scene in enumerate(selected_scenes)
        ]
        shot_plan = {
            "project_id": PROJECT_ID,
            "chapter_id": adaptation_scene.get("chapter_id", "chapter_001"),
            "created_at": utc_now(),
            "aspect_ratio": "9:16",
            "shot_count": len(shots),
            "shots": shots,
        }
        return shot_plan

    def _normalize_llm_shot_plan(
        self,
        shot_plan: dict[str, Any],
        adaptation_scene: dict[str, Any],
        asset_requirements: dict[str, Any],
        character: dict[str, Any],
    ) -> dict[str, Any]:
        source_scenes = adaptation_scene.get("adaptation_scenes") or []
        fallback_plan = self._run_mock(adaptation_scene, asset_requirements, {}, character)
        shots = shot_plan.get("shots") or []
        normalized_shots = []
        for index, raw_shot in enumerate(shots[:5], start=1):
            fallback = fallback_plan["shots"][(index - 1) % len(fallback_plan["shots"])]
            normalized_shots.append(self._normalize_llm_shot(index, raw_shot, fallback, source_scenes, character))
        if len(normalized_shots) < 3:
            normalized_shots = fallback_plan["shots"][:3]
        normalized = {
            "project_id": PROJECT_ID,
            "chapter_id": adaptation_scene.get("chapter_id", shot_plan.get("chapter_id", "chapter_001")),
            "created_at": utc_now(),
            "aspect_ratio": "9:16",
            "shot_count": len(normalized_shots),
            "shots": normalized_shots,
        }
        return normalized

    def _normalize_llm_shot(
        self,
        index: int,
        raw_shot: dict[str, Any],
        fallback: dict[str, Any],
        source_scenes: list[dict[str, Any]],
        character: dict[str, Any],
    ) -> dict[str, Any]:
        shot_id = f"shot_{index:03d}"
        source_scene_id = raw_shot.get("source_scene_id") or fallback.get("source_scene_id") or f"C001_S{index:03d}"
        scene_token = self._safe_token(source_scene_id)
        duration = raw_shot.get("duration_sec", fallback.get("duration_sec", 4))
        try:
            duration = int(duration)
        except (TypeError, ValueError):
            duration = 4
        duration = min(5, max(3, duration))
        raw_scene = raw_shot.get("scene") if isinstance(raw_shot.get("scene"), dict) else {}
        raw_characters = raw_shot.get("characters") if isinstance(raw_shot.get("characters"), list) else []
        characters = self._normalize_characters(raw_characters, fallback, character)
        props = self._normalize_props(raw_shot.get("props"), fallback)
        required_assets = self._normalize_required_assets(
            raw_shot.get("required_assets"),
            shot_id,
            scene_token,
            characters,
            props,
        )
        camera = raw_shot.get("camera") if isinstance(raw_shot.get("camera"), dict) else {}
        source_scene = source_scenes[index - 1] if index - 1 < len(source_scenes) else {}
        return {
            "shot_id": shot_id,
            "source_scene_id": str(source_scene_id),
            "duration_sec": duration,
            "visual_goal": self._clip(raw_shot.get("visual_goal") or source_scene.get("action") or fallback["visual_goal"], 160),
            "scene": {
                "location": self._clip(raw_scene.get("location") or source_scene.get("location") or fallback["scene"]["location"], 100),
                "time": self._clip(raw_scene.get("time") or fallback["scene"]["time"], 40),
                "weather": self._clip(raw_scene.get("weather") or fallback["scene"]["weather"], 40),
                "mood": self._clip(raw_scene.get("mood") or source_scene.get("emotion") or fallback["scene"]["mood"], 80),
            },
            "characters": characters,
            "props": props,
            "camera": {
                "shot_size": self._clip(camera.get("shot_size") or fallback["camera"]["shot_size"], 40),
                "movement": self._clip(camera.get("movement") or fallback["camera"]["movement"], 40),
                "aspect_ratio": "9:16",
            },
            "dialogue": self._normalize_dialogue(raw_shot.get("dialogue"), source_scene.get("dialogue")),
            "voiceover": self._clip(raw_shot.get("voiceover") or source_scene.get("action") or fallback["voiceover"], 180),
            "required_assets": required_assets,
        }

    def _normalize_characters(
        self,
        raw_characters: list[Any],
        fallback: dict[str, Any],
        character: dict[str, Any],
    ) -> list[dict[str, Any]]:
        items = raw_characters[:2] or fallback.get("characters", [])
        normalized = []
        for item in items:
            raw = item if isinstance(item, dict) else {}
            character_id = str(raw.get("character_id") or "character_001")
            if not character_id.startswith("character_"):
                character_id = "character_001"
            normalized.append(
                {
                    "character_id": character_id,
                    "name": self._clip(raw.get("name") or character.get("name") or character_id, 40),
                    "position": self._clip(raw.get("position") or "center", 40),
                    "pose": self._safe_token(raw.get("pose") or "standing"),
                    "action": self._safe_token(raw.get("action") or "look"),
                    "emotion": self._safe_token(raw.get("emotion") or "alert"),
                    "angle": "3/4_front" if raw.get("angle") in {None, "", "3q_front", "3/4_front"} else self._clip(raw.get("angle"), 40),
                }
            )
        return normalized or fallback["characters"]

    def _normalize_props(self, raw_props: Any, fallback: dict[str, Any]) -> list[dict[str, str]]:
        items = raw_props if isinstance(raw_props, list) else []
        normalized = []
        for item in items[:3]:
            raw = item if isinstance(item, dict) else {}
            prop_id = self._safe_token(raw.get("prop_id") or "")
            if not prop_id:
                continue
            if not prop_id.startswith("prop_"):
                prop_id = f"prop_{prop_id}"
            normalized.append({"prop_id": prop_id, "position": self._clip(raw.get("position") or "foreground", 40)})
        return normalized or fallback.get("props", [])

    def _normalize_required_assets(
        self,
        raw_assets: Any,
        shot_id: str,
        scene_token: str,
        characters: list[dict[str, Any]],
        props: list[dict[str, str]],
    ) -> list[str]:
        allowed = []
        if isinstance(raw_assets, list):
            for asset_id in raw_assets:
                asset_token = self._safe_token(asset_id)
                if asset_token.startswith(("character_", "scene_", "prop_", "audio_")):
                    allowed.append(asset_token)
        generated = []
        for character in characters:
            angle_token = "3q_front" if character.get("angle") == "3/4_front" else self._safe_token(character.get("angle"))
            generated.append(
                "_".join(
                    [
                        str(character.get("character_id", "character_001")),
                        self._safe_token(character.get("pose") or "standing"),
                        angle_token,
                        self._safe_token(character.get("emotion") or "alert"),
                    ]
                )
            )
        generated.append(f"scene_{scene_token.lower()}_background")
        generated.extend(f"{prop['prop_id']}_item" for prop in props)
        generated.append(f"audio_{shot_id}_voiceover")
        merged = []
        for asset_id in [*generated, *allowed]:
            if asset_id not in merged:
                merged.append(asset_id)
        return merged

    def _normalize_dialogue(self, raw_dialogue: Any, fallback_dialogue: Any) -> list[dict[str, str]]:
        if isinstance(raw_dialogue, list):
            normalized = []
            for item in raw_dialogue[:3]:
                if isinstance(item, dict):
                    text = self._clip(item.get("text") or "", 120)
                    speaker = self._clip(item.get("speaker") or "unknown", 40)
                else:
                    text = self._clip(item, 120)
                    speaker = "unknown"
                if text:
                    normalized.append({"speaker": speaker, "text": text})
            if normalized:
                return normalized
        return self._dialogue_items(fallback_dialogue)

    def _build_shot(
        self,
        index: int,
        scene: dict[str, Any],
        asset_requirements: dict[str, Any],
        story_bible: dict[str, Any],
        character: dict[str, Any],
    ) -> dict[str, Any]:
        pattern = SHOT_PATTERNS[(index - 1) % len(SHOT_PATTERNS)]
        shot_id = f"shot_{index:03d}"
        source_scene_id = self._safe_token(scene.get("scene_id") or f"scene_{index:03d}")
        character_id = self._main_character_id(scene)
        character_asset_id = f"{character_id}_{pattern['pose']}_3q_front_{pattern['emotion']}"
        scene_asset_id = f"scene_{source_scene_id.lower()}_background"
        prop_ids = self._prop_ids_for_scene(scene, asset_requirements)
        prop_asset_ids = [f"{prop_id}_item" for prop_id in prop_ids]
        audio_asset_id = f"audio_{shot_id}_voiceover"

        dialogue = self._dialogue_items(scene.get("dialogue"))
        voiceover = self._clip(scene.get("action") or story_bible.get("logline") or "Video MVP shot voiceover.", 180)
        duration = 3 + (index % 3)

        return {
            "shot_id": shot_id,
            "source_scene_id": scene.get("scene_id", source_scene_id),
            "duration_sec": duration,
            "visual_goal": self._clip(scene.get("action") or scene.get("location") or "Establish the scene.", 160),
            "scene": {
                "location": self._clip(scene.get("location") or f"location_{index:03d}", 100),
                "time": "night",
                "weather": "windy",
                "mood": self._clip(scene.get("emotion") or "tense", 80),
            },
            "characters": [
                {
                    "character_id": character_id,
                    "name": character.get("name", character_id),
                    "position": "center",
                    "pose": pattern["pose"],
                    "action": pattern["action"],
                    "emotion": pattern["emotion"],
                    "angle": "3/4_front",
                }
            ],
            "props": [
                {"prop_id": prop_id, "position": "foreground" if idx == 0 else "background"}
                for idx, prop_id in enumerate(prop_ids)
            ],
            "camera": {
                "shot_size": pattern["shot_size"],
                "movement": pattern["movement"],
                "aspect_ratio": "9:16",
            },
            "dialogue": dialogue,
            "voiceover": voiceover,
            "required_assets": [character_asset_id, scene_asset_id, *prop_asset_ids, audio_asset_id],
        }

    def _main_character_id(self, scene: dict[str, Any]) -> str:
        characters = scene.get("characters") or []
        for item in characters:
            character_id = str(item)
            if character_id.startswith("character_"):
                return character_id
        return "character_001"

    def _prop_ids_for_scene(self, scene: dict[str, Any], asset_requirements: dict[str, Any]) -> list[str]:
        scene_assets = [str(item) for item in scene.get("assets", []) if str(item).startswith("prop_")]
        if scene_assets:
            return scene_assets[:2]
        props = asset_requirements.get("required_assets", {}).get("props", [])
        return [str(item.get("prop_id")) for item in props[:1] if item.get("prop_id")]

    def _dialogue_items(self, dialogue: Any) -> list[dict[str, str]]:
        if not dialogue:
            return []
        text = str(dialogue).replace("\n", " ")
        parts = [part.strip() for part in text.split("/") if part.strip()]
        return [{"speaker": "unknown", "text": self._clip(part, 120)} for part in parts[:2]]

    def _clip(self, value: Any, limit: int) -> str:
        text = str(value or "").strip()
        if len(text) <= limit:
            return text
        return text[: limit - 3].rstrip() + "..."

    def _safe_token(self, value: Any) -> str:
        text = str(value or "").strip().lower()
        cleaned = [char if char.isalnum() else "_" for char in text]
        token = "".join(cleaned).strip("_")
        return token or "scene_001"
