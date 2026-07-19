from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now


class PlatformShotFramePromptBuilderAgent(VideoBaseAgent):
    agent_name = "PlatformShotFramePromptBuilderAgent"
    stage_id = "shot_frame_prompts"
    input_files = [
        "video_mvp/shot_table.json",
        "video_mvp/platform_script.json",
        "video_mvp/source_event_ledger.json",
        "story_bible.json",
        "characters/character_001.json",
    ]
    output_files = ["video_mvp/shot_frame_prompts.json", "video_mvp/shot_frame_registry.json"]

    def run(self) -> dict[str, Any]:
        table = self.read_video_json("shot_table.json")
        script = self.read_video_json("platform_script.json")
        ledger = self.read_video_json("source_event_ledger.json")
        story = self.read_project_json("story_bible.json")
        character = self.read_project_json("characters/character_001.json")
        event_by_id = {
            str(item.get("event_id")): item
            for item in ledger.get("events", [])
            if isinstance(item, dict) and item.get("event_id")
        }
        shots = [item for item in table.get("shots", []) if isinstance(item, dict)]
        prompts = [self._prompt(index, shot, shots, event_by_id, script) for index, shot in enumerate(shots)]
        result = {
            "project_id": str(table.get("project_id") or PROJECT_ID),
            "chapter_id": str(table.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "style_contract": {
                "genre": story.get("genre"),
                "tone": story.get("tone"),
                "character_anchor": character.get("appearance"),
                "format": "cinematic photorealistic Chinese survival fantasy, vertical 9:16",
                "color_arc": "cold desaturated harbor, warmer conflict skin tones, restrained cyan anomaly at the ending",
                "continuity_rule": "keep faces, age, costume, weather, prop ownership, and screen direction consistent across adjacent shots",
            },
            "prompt_count": len(prompts),
            "prompts": prompts,
        }
        self.write_video_json("shot_frame_prompts.json", result)
        self._ensure_registry(result)
        return result

    def _prompt(
        self,
        index: int,
        shot: dict[str, Any],
        shots: list[dict[str, Any]],
        event_by_id: dict[str, dict[str, Any]],
        script: dict[str, Any],
    ) -> dict[str, Any]:
        event_ids = [str(item) for item in shot.get("source_event_ids", []) if str(item)]
        event_contract = [event_by_id[event_id] for event_id in event_ids if event_id in event_by_id]
        truth = "; ".join(
            f"{item.get('actor')} -> {item.get('action')} -> {item.get('object')} -> {item.get('result')}"
            for item in event_contract
        )
        references = self._references(index, shot, shots)
        forbidden = [str(item) for item in script.get("source_contract", {}).get("forbidden_claims", []) if str(item)]
        chinese = (
            f"电影级写实竖屏9:16，海洋异界初始港，人物与前镜服装面貌连续。"
            f"镜头任务：{shot.get('action')} 场景：{shot.get('location')}。"
            f"事实约束：{truth}。镜头：{shot.get('camera')}。情绪：{shot.get('emotion')}。"
            "必须在单帧中清楚证明动作主体、接触动作、关键物体和动作后的归属或位置；自然电影光，层次清楚，构图留出安全字幕区。"
        )
        english = (
            "Cinematic photorealistic vertical 9:16 frame in a weathered ocean-fantasy harbor. "
            f"Exact visual action: {shot.get('action')}. Location: {shot.get('location')}. "
            f"Source-truth contract: {truth}. Camera: {shot.get('camera')}. Emotion: {shot.get('emotion')}. "
            "Clearly prove actor, physical contact, key object, and the resulting ownership or position in one readable frame; "
            "natural cinematic lighting, coherent faces and wardrobe, strong depth, clean lower subtitle-safe area."
        )
        negative = "; ".join(
            [
                "no credential card or qualification badge unless explicitly present in this shot",
                "no complete glowing map; only a torn partial chart when the chart appears",
                "no reversed handoff or wrong object owner",
                "no modern city, firearms, logos, text, watermark, extra fingers, duplicate characters, plastic skin",
                *forbidden,
            ]
        )
        prompt_hash = hashlib.sha256(
            json.dumps(
                {"shot_id": shot.get("shot_id"), "events": event_ids, "zh": chinese, "negative": negative},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        return {
            "shot_id": str(shot.get("shot_id") or ""),
            "source_event_ids": event_ids,
            "visual_strategy": str(shot.get("visual_strategy") or "unique_state_change_frame"),
            "prompt_hash": prompt_hash,
            "continuity_reference_shot_ids": references,
            "chinese_prompt": chinese,
            "english_prompt": english,
            "negative_prompt": negative,
            "aspect_ratio": "9:16",
        }

    def _references(self, index: int, shot: dict[str, Any], shots: list[dict[str, Any]]) -> list[str]:
        wanted_characters = set(str(item) for item in shot.get("characters", []) if str(item))
        references: list[str] = []
        for prior in reversed(shots[:index]):
            if not prior.get("source_frame_id"):
                continue
            prior_characters = set(str(item) for item in prior.get("characters", []) if str(item))
            if wanted_characters and wanted_characters.intersection(prior_characters):
                references.append(str(prior.get("shot_id")))
            if len(references) >= 2:
                break
        return list(reversed(references))

    def _ensure_registry(self, prompts: dict[str, Any]) -> None:
        path = self.video_path("shot_frame_registry.json")
        if path.is_file():
            registry = self.read_video_json("shot_frame_registry.json")
        else:
            registry = {"project_id": str(prompts.get("project_id") or PROJECT_ID), "created_at": utc_now(), "frames": []}
        records = [item for item in registry.get("frames", []) if isinstance(item, dict)]
        records.extend(self._exact_event_rebindings(prompts, records))
        registry["frames"] = records
        registry["created_at"] = utc_now()
        self.write_video_json("shot_frame_registry.json", registry)

    def _exact_event_rebindings(
        self,
        prompts: dict[str, Any],
        records: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Reuse approved frames after beat reordering when the source-event contract is identical.

        Shot ids are positional, so a content rewrite commonly moves an unchanged source event to a
        different id. Requiring the old id would discard a valid, reviewed frame. The event tuple is
        the stable content address. Duplicate event tuples are assigned from the end of the episode
        first so an ordinary chronological beat keeps the old frame and a cold-open repeat remains
        explicitly unbound for a distinct image.
        """
        prompt_items = [item for item in prompts.get("prompts", []) if isinstance(item, dict)]
        existing_current = {
            (
                str(item.get("shot_id") or ""),
                tuple(str(event_id) for event_id in item.get("source_event_ids", [])),
            )
            for item in records
            if item.get("status") in {"generated", "approved"}
        }
        claimed_frame_ids = {
            str(item.get("source_frame_id") or "")
            for item in records
            if item.get("status") in {"generated", "approved"}
            and any(
                str(prompt.get("shot_id") or "") == str(item.get("shot_id") or "")
                and tuple(str(event_id) for event_id in prompt.get("source_event_ids", []))
                == tuple(str(event_id) for event_id in item.get("source_event_ids", []))
                for prompt in prompt_items
            )
        }
        additions: list[dict[str, Any]] = []
        for prompt in reversed(prompt_items):
            shot_id = str(prompt.get("shot_id") or "")
            event_ids = tuple(str(item) for item in prompt.get("source_event_ids", []))
            if not shot_id or not event_ids or (shot_id, event_ids) in existing_current:
                continue
            candidates = [
                item
                for item in records
                if item.get("status") in {"generated", "approved"}
                and tuple(str(event_id) for event_id in item.get("source_event_ids", [])) == event_ids
                and str(item.get("source_frame_id") or "") not in claimed_frame_ids
            ]
            for candidate in reversed(candidates):
                source_frame_id = str(candidate.get("source_frame_id") or "")
                if not source_frame_id or not (self.video_dir / "shot_frames" / f"{source_frame_id}.png").is_file():
                    continue
                additions.append(
                    {
                        "shot_id": shot_id,
                        "source_frame_id": source_frame_id,
                        "source_event_ids": list(event_ids),
                        "prompt_hash": str(prompt.get("prompt_hash") or ""),
                        "status": "approved",
                        "file_path": f"video_mvp/shot_frames/{source_frame_id}.png",
                        "created_at": utc_now(),
                        "reused_from_shot_id": str(candidate.get("shot_id") or ""),
                        "reuse_reason": "exact_source_event_contract",
                    }
                )
                claimed_frame_ids.add(source_frame_id)
                existing_current.add((shot_id, event_ids))
                break
        return additions
