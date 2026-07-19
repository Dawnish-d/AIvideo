from __future__ import annotations

import json
import re
from copy import deepcopy
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoAgentError, VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import read_text, utc_now


class PlatformScriptPlannerAgent(VideoBaseAgent):
    agent_name = "PlatformScriptPlannerAgent"
    stage_id = "platform_script"
    input_files = [
        "chapters/chapter_001/final.md",
        "chapters/chapter_001/adaptation_scene.json",
        "video_mvp/source_event_ledger.json",
        "story_bible.json",
        "characters/character_001.json",
    ]
    output_files = ["video_mvp/platform_script.json"]

    def __init__(
        self,
        project_dir: str | Path,
        video_dir: str | Path | None = None,
        *,
        use_mock: bool = True,
        platform: str = "douyin",
        target_duration_sec: float = 45,
    ) -> None:
        super().__init__(project_dir, video_dir, use_mock=use_mock)
        self.platform = platform if platform in {"douyin", "bilibili", "generic"} else "generic"
        self.target_duration_sec = max(15.0, min(180.0, float(target_duration_sec)))

    def run(self) -> dict[str, Any]:
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        adaptation = self.read_project_json("chapters/chapter_001/adaptation_scene.json")
        story_bible = self.read_project_json("story_bible.json")
        character = self.read_project_json("characters/character_001.json")
        source_ledger = self.read_video_json("source_event_ledger.json")
        script = (
            self._run_mock(chapter, adaptation, story_bible, character)
            if self.use_mock
            else self._run_llm(chapter, adaptation, story_bible, character, source_ledger)
        )
        script["project_id"] = PROJECT_ID
        script["chapter_id"] = str(adaptation.get("chapter_id") or "chapter_001")
        script["created_at"] = utc_now()
        script["beat_count"] = len(script.get("beats", []))
        self.write_video_json("platform_script.json", script)
        return script

    def revise(self, script: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
        if self.use_mock:
            return script
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        adaptation = self.read_project_json("chapters/chapter_001/adaptation_scene.json")
        story_bible = self.read_project_json("story_bible.json")
        source_ledger = self.read_video_json("source_event_ledger.json")
        compact = self._compact_draft(script)
        schema = json.dumps(self.schema_data("platform_script_draft.schema.json"), ensure_ascii=False)
        user_prompt = "\n".join(
            [
                "Revise the current compact platform script so every failed local quality check is fixed.",
                "Preserve strong existing beats and exact source truth. Do not add unsupported completed outcomes.",
                "Return only the compact draft schema below.",
                schema,
                "--- LOCAL REVIEW ---",
                json.dumps(review, ensure_ascii=False, indent=2),
                "--- CURRENT COMPACT DRAFT ---",
                json.dumps(compact, ensure_ascii=False, indent=2),
                "--- chapters/chapter_001/final.md ---",
                chapter,
                "--- chapters/chapter_001/adaptation_scene.json ---",
                json.dumps(adaptation, ensure_ascii=False, indent=2),
                "--- SOURCE EVENT LEDGER (authoritative factual contract) ---",
                json.dumps(source_ledger, ensure_ascii=False, separators=(",", ":")),
            ]
        )
        revised_draft = self.call_llm_json_with_schema(
            self.prompt_text("platform_script_planner_prompt.md"),
            user_prompt,
            "platform_script_draft.schema.json",
        )
        revised = self._normalize_llm_draft(revised_draft, adaptation, story_bible)
        revised["project_id"] = PROJECT_ID
        revised["chapter_id"] = str(adaptation.get("chapter_id") or "chapter_001")
        revised["created_at"] = utc_now()
        revised["beat_count"] = len(revised.get("beats", []))
        revised["revision_of"] = str(script.get("created_at") or "initial")
        self.write_video_json("platform_script.json", revised)
        return revised

    def revise_spoken_timing(self, script: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
        if self.use_mock:
            return script
        failing_ids = self._spoken_timing_failure_ids(review)
        if not failing_ids:
            return script
        beats = []
        for beat in script.get("beats", []):
            if not isinstance(beat, dict) or str(beat.get("beat_id")) not in failing_ids:
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            duration = float(beat.get("duration_sec") or 0)
            beats.append(
                {
                    "beat_id": beat.get("beat_id"),
                    "role": beat.get("narrative_role"),
                    "duration_sec": duration,
                    "max_spoken_chars": max(3, int(max(0.8, duration - 0.4) * 4.0)),
                    "audio_type": audio.get("type"),
                    "speaker": audio.get("speaker"),
                    "current_text": audio.get("text"),
                    "visual": beat.get("visual_action"),
                    "on_screen_text": beat.get("on_screen_text"),
                    "source_evidence": beat.get("source_evidence", []),
                }
            )
        prompt = "\n".join(
            [
                "Repair the spoken timing for every supplied beat.",
                json.dumps(beats, ensure_ascii=False, separators=(",", ":")),
            ]
        )
        result = self.call_llm_json_with_schema(
            self.prompt_text("platform_dialogue_timing_prompt.md"),
            prompt,
            "platform_dialogue_timing_revision.schema.json",
        )
        revised = deepcopy(script)
        protagonist_name = str(
            self.read_project_json("characters/character_001.json").get("name") or "主角"
        )
        by_id = {
            str(item.get("beat_id")): item
            for item in result.get("revisions", [])
            if isinstance(item, dict) and str(item.get("beat_id")) in failing_ids
        }
        for beat in revised.get("beats", []):
            if not isinstance(beat, dict):
                continue
            item = by_id.get(str(beat.get("beat_id")))
            if not item:
                continue
            beat["audio"]["type"] = str(item.get("audio_type") or beat["audio"].get("type") or "narration")
            beat["audio"]["speaker"] = str(item.get("speaker") or beat["audio"].get("speaker") or "旁白")
            beat["audio"]["text"] = str(item.get("text") or "")
        self._normalize_source_voice(revised.get("beats", []))
        revised["created_at"] = utc_now()
        revised["revision_of"] = str(script.get("created_at") or "initial")
        self.write_video_json("platform_script.json", revised)
        return revised

    def revise_audio_bridges(self, script: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
        """Repair only silent causal windows without replanning validated visuals."""
        if self.use_mock:
            return script
        failing_ids = self._audio_bridge_failure_ids(review, script)
        if not failing_ids:
            return script
        ledger = self.read_video_json("source_event_ledger.json")
        event_by_id = {
            str(item.get("event_id")): item
            for item in ledger.get("events", [])
            if isinstance(item, dict) and item.get("event_id")
        }
        beats: list[dict[str, Any]] = []
        for beat in script.get("beats", []):
            if not isinstance(beat, dict) or str(beat.get("beat_id")) not in failing_ids:
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            duration = float(beat.get("duration_sec") or 0)
            source_events = [
                {
                    "event_id": event_id,
                    "actor": event_by_id.get(event_id, {}).get("actor"),
                    "action": event_by_id.get(event_id, {}).get("action"),
                    "object": event_by_id.get(event_id, {}).get("object"),
                    "result": event_by_id.get(event_id, {}).get("result"),
                    "evidence": event_by_id.get(event_id, {}).get("source_excerpt"),
                }
                for event_id in beat.get("source_event_ids", [])
                if str(event_id) in event_by_id
            ]
            beats.append(
                {
                    "beat_id": beat.get("beat_id"),
                    "role": beat.get("narrative_role"),
                    "duration_sec": duration,
                    "max_spoken_chars": max(3, int(max(0.8, duration - 0.35) * 4.0)),
                    "current_audio_type": audio.get("type"),
                    "current_speaker": audio.get("speaker"),
                    "current_text": audio.get("text"),
                    "visual": beat.get("visual_action"),
                    "state_change": beat.get("causal_link", {}).get("state_change"),
                    "source_events": source_events,
                }
            )
        prompt = "\n".join(
            [
                "Repair this complete failed silent window. Return every beat once in the same order.",
                json.dumps(beats, ensure_ascii=False, separators=(",", ":")),
            ]
        )
        result = self.call_llm_json_with_schema(
            self.prompt_text("platform_audio_bridge_prompt.md"),
            prompt,
            "platform_dialogue_timing_revision.schema.json",
        )
        revised = deepcopy(script)
        by_id = {
            str(item.get("beat_id")): item
            for item in result.get("revisions", [])
            if isinstance(item, dict) and str(item.get("beat_id")) in failing_ids
        }
        for beat in revised.get("beats", []):
            if not isinstance(beat, dict):
                continue
            item = by_id.get(str(beat.get("beat_id")))
            if not item:
                continue
            audio_type = str(item.get("audio_type") or "silence")
            speaker = str(item.get("speaker") or "").strip()
            if audio_type == "internal" and speaker in {"", "旁白", "叙述", "系统"}:
                speaker = protagonist_name
            elif audio_type == "narration" and speaker not in {"", "旁白", "叙述"}:
                audio_type = "internal"
            beat["audio"]["type"] = audio_type
            beat["audio"]["speaker"] = speaker or ("旁白" if audio_type == "narration" else "")
            beat["audio"]["text"] = "" if audio_type == "silence" else str(item.get("text") or "").strip()
        revised["created_at"] = utc_now()
        revised["revision_of"] = str(script.get("created_at") or "initial")
        self.write_video_json("platform_script.json", revised)
        return revised

    def _spoken_timing_failure_ids(self, review: dict[str, Any]) -> set[str]:
        ids: set[str] = set()
        for check in review.get("checks", []):
            if not isinstance(check, dict) or check.get("name") != "spoken_duration_fit":
                continue
            for detail in check.get("details", []):
                match = re.match(r"(beat_\d+):", str(detail))
                if match:
                    ids.add(match.group(1))
        return ids

    def _audio_bridge_failure_ids(self, review: dict[str, Any], script: dict[str, Any]) -> set[str]:
        ids: set[str] = set()
        for check in review.get("checks", []):
            if not isinstance(check, dict) or check.get("name") != "audio_causal_bridges":
                continue
            for detail in check.get("details", []):
                match = re.match(r"(beat_(\d+))\.\.(beat_(\d+)):", str(detail))
                if not match:
                    continue
                start, end = int(match.group(2)), int(match.group(4))
                ids.update(f"beat_{index:03d}" for index in range(start, end + 1))
        if ids:
            return ids
        return {
            str(beat.get("beat_id"))
            for beat in script.get("beats", [])
            if isinstance(beat, dict)
            and str(beat.get("audio", {}).get("type") or "") == "silence"
        }

    def _compact_draft(self, script: dict[str, Any]) -> dict[str, Any]:
        beats = []
        for index, beat in enumerate(script.get("beats", []), start=1):
            if not isinstance(beat, dict):
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            audio_type = str(audio.get("type") or "narration")
            evidence = beat.get("source_evidence") if isinstance(beat.get("source_evidence"), list) else []
            beats.append(
                {
                    "beat_index": index,
                    "source_scene_id": str(beat.get("source_scene_id") or "unknown"),
                    "source_event_ids": [
                        str(item) for item in beat.get("source_event_ids", []) if str(item)
                    ] or ["event_001"],
                    "caused_by_beat_index": self._dependency_index(beat, index),
                    "state_change": str(beat.get("causal_link", {}).get("state_change") or "状态发生变化"),
                    "visual_strategy": str(beat.get("visual_strategy") or "unique_state_change_frame"),
                    "narrative_role": str(beat.get("narrative_role") or "setup"),
                    "duration_sec": float(beat.get("duration_sec") or 3),
                    "audio_type": audio_type,
                    "speaker": str(audio.get("speaker") or "旁白"),
                    "narration": str(audio.get("text") or "") if audio_type in {"narration", "internal"} else "",
                    "dialogue": str(audio.get("text") or "") if audio_type in {"dialogue", "system"} else "",
                    "onscreen_text": str(beat.get("on_screen_text") or ""),
                    "visual": str(beat.get("visual_action") or ""),
                    "shot_size": str(beat.get("camera", {}).get("shot_size") or "medium"),
                    "camera_movement": str(beat.get("camera", {}).get("movement") or "static"),
                    "visual_focus": str(beat.get("camera", {}).get("focus") or "subject"),
                    "source_evidence": evidence[0] if evidence else {
                        "source_file": "chapters/chapter_001/final.md",
                        "excerpt": str(audio.get("text") or "source"),
                    },
                }
            )
        return {
            "platform": str(script.get("target", {}).get("platform") or self.platform),
            "duration_seconds": float(script.get("target", {}).get("target_duration_sec") or self.target_duration_sec),
            "aspect_ratio": "9:16",
            "title": str(script.get("source_contract", {}).get("premise") or "Platform short"),
            "beats": beats,
            "source_contract": {
                "selected_event_ids": script.get("source_contract", {}).get("selected_event_ids", []) or list(
                    dict.fromkeys(
                        event_id
                        for beat in script.get("beats", [])
                        if isinstance(beat, dict)
                        for event_id in beat.get("source_event_ids", [])
                        if str(event_id)
                    )
                ),
                "forbidden_claims": script.get("source_contract", {}).get("forbidden_claims", [])
            },
        }

    def _run_llm(
        self,
        chapter: str,
        adaptation: dict[str, Any],
        story_bible: dict[str, Any],
        character: dict[str, Any],
        source_ledger: dict[str, Any],
    ) -> dict[str, Any]:
        system_prompt = self.prompt_text("platform_script_planner_prompt.md")
        draft_schema = json.dumps(self.schema_data("platform_script_draft.schema.json"), ensure_ascii=False)
        user_prompt = "\n".join(
            [
                f"Target platform: {self.platform}",
                f"Target duration: {self.target_duration_sec:.1f} seconds",
                "Target output: a coherent vertical short that dramatizes the source instead of summarizing it.",
                "Use exact short excerpts in source_evidence and identify their source_file exactly.",
                "Character and asset IDs from the supplied JSON should be preserved where available.",
                "Return the compact flat draft schema below exactly. Keep each string concise.",
                draft_schema,
                "",
                "--- chapters/chapter_001/final.md ---",
                chapter,
                "--- chapters/chapter_001/adaptation_scene.json ---",
                json.dumps(adaptation, ensure_ascii=False, indent=2),
                "--- story_bible.json ---",
                json.dumps(story_bible, ensure_ascii=False, indent=2),
                "--- characters/character_001.json ---",
                json.dumps(character, ensure_ascii=False, indent=2),
                "--- SOURCE EVENT LEDGER (authoritative factual contract) ---",
                json.dumps(source_ledger, ensure_ascii=False, separators=(",", ":")),
            ]
        )
        draft = self.call_llm_json_with_schema(system_prompt, user_prompt, "platform_script_draft.schema.json")
        return self._normalize_llm_draft(draft, adaptation, story_bible)

    def _normalize_llm_draft(
        self,
        draft: dict[str, Any],
        adaptation: dict[str, Any],
        story_bible: dict[str, Any],
    ) -> dict[str, Any]:
        scenes = [item for item in adaptation.get("adaptation_scenes", []) if isinstance(item, dict)]
        scene_by_id = {str(scene.get("scene_id")): scene for scene in scenes}
        ledger_data = self.read_video_json("source_event_ledger.json")
        normalized_beats = []
        for index, raw in enumerate(draft.get("beats", []), start=1):
            if not isinstance(raw, dict):
                continue
            source_scene_id = str(raw.get("source_scene_id") or "unknown")
            scene = scene_by_id.get(source_scene_id, {})
            dialogue = str(raw.get("dialogue") or "").strip()
            narration = str(raw.get("narration") or "").strip()
            audio_type = str(raw.get("audio_type") or ("dialogue" if dialogue else "narration"))
            audio_text = "" if audio_type == "silence" else dialogue or narration or str(raw.get("onscreen_text") or "")
            caused_by = int(raw.get("caused_by_beat_index") or 0)
            if caused_by < 0 or caused_by >= index:
                caused_by = 0 if index == 1 else index - 1
            source_event_ids = [
                str(item) for item in raw.get("source_event_ids", []) if re.fullmatch(r"event_\d{3,}", str(item))
            ] or ["event_001"]
            visual_strategy = str(raw.get("visual_strategy") or "unique_state_change_frame")
            if visual_strategy not in {
                "unique_action_frame",
                "unique_state_change_frame",
                "insert",
                "reaction",
                "reusable_establishing",
                "reusable_dialogue",
            }:
                visual_strategy = "unique_state_change_frame"
            normalized_beats.append(
                {
                    "beat_id": f"beat_{index:03d}",
                    "order": index,
                    "source_scene_id": source_scene_id,
                    "source_event_ids": source_event_ids,
                    "causal_link": {
                        "depends_on_beat_id": "" if caused_by == 0 else f"beat_{caused_by:03d}",
                        "state_change": str(raw.get("state_change") or "状态发生变化"),
                    },
                    "visual_strategy": visual_strategy,
                    "requires_unique_frame": visual_strategy in {
                        "unique_action_frame",
                        "unique_state_change_frame",
                        "insert",
                    },
                    "narrative_role": str(raw.get("narrative_role") or "setup"),
                    "duration_sec": float(raw.get("duration_sec") or 3),
                    "visual_action": str(raw.get("visual") or ""),
                    "on_screen_text": str(raw.get("onscreen_text") or ""),
                    "audio": {
                        "type": audio_type,
                        "speaker": str(raw.get("speaker") or ("角色" if dialogue else "旁白")),
                        "text": audio_text,
                        "delivery": self._delivery(str(raw.get("narrative_role") or "setup")),
                    },
                    "camera": {
                        "shot_size": str(raw.get("shot_size") or "medium"),
                        "movement": str(raw.get("camera_movement") or "static"),
                        "focus": str(raw.get("visual_focus") or "subject"),
                    },
                    "continuity": {
                        "location": str(scene.get("location") or ""),
                        "characters": [str(item) for item in scene.get("characters", [])],
                        "props": [str(item) for item in scene.get("assets", []) if str(item).startswith("prop_")],
                        "emotion": str(scene.get("emotion") or ""),
                    },
                    "source_evidence": [raw.get("source_evidence")],
                }
            )
        if not normalized_beats:
            raise VideoAgentError("The compact platform script contained no usable beats.")
        normalized_beats = self._split_merged_decisive_actions(normalized_beats, ledger_data)
        for index, beat in enumerate(normalized_beats, start=1):
            beat["beat_id"] = f"beat_{index:03d}"
            beat["order"] = index
            if index == 1:
                beat["causal_link"]["depends_on_beat_id"] = ""
            elif not beat["causal_link"].get("depends_on_beat_id") or beat["causal_link"]["depends_on_beat_id"] not in {
                item["beat_id"] for item in normalized_beats[: index - 1]
            }:
                beat["causal_link"]["depends_on_beat_id"] = f"beat_{index - 1:03d}"
        self._normalize_source_voice(normalized_beats)
        self._fit_platform_duration(normalized_beats, self.target_duration_sec)
        self._ground_source_evidence(normalized_beats)
        forbidden = [
            str(item) for item in draft.get("source_contract", {}).get("forbidden_claims", []) if str(item)
        ]
        valid_ledger_ids = {
            str(item.get("event_id"))
            for item in ledger_data.get("events", [])
            if isinstance(item, dict) and item.get("event_id")
        }

        event_order_by_id = {
            str(item.get("event_id")): int(item.get("order") or 0)
            for item in ledger_data.get("events", [])
            if isinstance(item, dict) and item.get("event_id")
        }
        selected = [
            event_id
            for beat in normalized_beats
            for event_id in beat.get("source_event_ids", [])
            if event_id in valid_ledger_ids
        ]
        selected = list(dict.fromkeys(selected)) or [next(iter(valid_ledger_ids), "event_001")]
        first_orders = [
            event_order_by_id[event_id]
            for event_id in normalized_beats[0].get("source_event_ids", [])
            if event_id in event_order_by_id
        ]
        second_orders = [
            event_order_by_id[event_id]
            for event_id in normalized_beats[1].get("source_event_ids", [])
            if event_id in event_order_by_id
        ] if len(normalized_beats) > 1 else []
        is_cold_open = (
            normalized_beats[0]["source_scene_id"] != scenes[0].get("scene_id")
            or bool(first_orders and second_orders and min(first_orders) > min(second_orders))
        )
        for index, beat in enumerate(normalized_beats):
            if index == 0 or (is_cold_open and index == 1):
                beat["causal_link"]["depends_on_beat_id"] = ""
            else:
                beat["causal_link"]["depends_on_beat_id"] = normalized_beats[index - 1]["beat_id"]
        ledger_facts = [
            str(item.get("statement"))
            for item in ledger_data.get("continuity_constraints", [])
            if isinstance(item, dict) and str(item.get("statement") or "").strip()
        ]
        ledger_facts.extend(
            str(item) for item in ledger_data.get("unresolved_states", []) if str(item).strip()
        )
        return {
            "project_id": PROJECT_ID,
            "chapter_id": str(adaptation.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "target": {
                "platform": str(draft.get("platform") or self.platform),
                "aspect_ratio": "9:16",
                "target_duration_sec": float(draft.get("duration_seconds") or self.target_duration_sec),
                "content_mode": "dramatic_short",
                "audience": "Chinese fantasy and survival-fiction viewers",
            },
            "source_contract": {
                "premise": self._clip(story_bible.get("logline") or draft.get("title"), 180),
                "required_facts": list(dict.fromkeys(ledger_facts))
                or [self._clip(scene.get("action"), 100) for scene in scenes],
                "selected_event_ids": selected,
                "forbidden_claims": forbidden,
            },
            "hook": {
                "type": "cold_open" if is_cold_open else "direct",
                "text": normalized_beats[0]["audio"]["text"] or normalized_beats[0]["on_screen_text"],
                "payoff_beat_id": normalized_beats[-1]["beat_id"],
            },
            "beats": normalized_beats,
            "ending": {
                "type": "source_cliffhanger",
                "text": normalized_beats[-1]["audio"]["text"] or normalized_beats[-1]["on_screen_text"],
                "open_question": "下一段因果尚未解决。",
            },
        }

    def _split_merged_decisive_actions(
        self,
        beats: list[dict[str, Any]],
        ledger: dict[str, Any],
    ) -> list[dict[str, Any]]:
        event_by_id = {
            str(item.get("event_id")): item
            for item in ledger.get("events", [])
            if isinstance(item, dict) and item.get("event_id")
        }
        decisive_tokens = [
            "拿", "夺", "扯", "抢", "抓", "割", "切", "躲", "避", "砸", "落", "掉", "露出",
            "归还", "递还", "交还", "攥", "交给",
        ]
        expanded: list[dict[str, Any]] = []
        for beat in beats:
            event_ids = [str(item) for item in beat.get("source_event_ids", []) if str(item) in event_by_id]
            decisive = [
                event_id
                for event_id in event_ids
                if event_by_id[event_id].get("importance") == "critical"
                and any(token in str(event_by_id[event_id].get("action") or "") for token in decisive_tokens)
            ]
            if len(decisive) <= 1:
                expanded.append(beat)
                continue
            groups: dict[str, list[str]] = {event_id: [event_id] for event_id in decisive}
            decisive_positions = {event_id: event_ids.index(event_id) for event_id in decisive}
            for event_id in event_ids:
                if event_id in groups:
                    continue
                position = event_ids.index(event_id)
                nearest = min(
                    decisive,
                    key=lambda candidate: (
                        abs(decisive_positions[candidate] - position),
                        0 if decisive_positions[candidate] >= position else 1,
                    ),
                )
                groups[nearest].append(event_id)
            for group in groups.values():
                group.sort(key=event_ids.index)
            duration_each = max(1.2, float(beat.get("duration_sec") or 3) / len(decisive))
            for offset, event_id in enumerate(decisive):
                event = event_by_id[event_id]
                clone = deepcopy(beat)
                clone["source_event_ids"] = groups[event_id]
                clone["duration_sec"] = round(duration_each, 2)
                clone["visual_strategy"] = "unique_action_frame"
                clone["requires_unique_frame"] = True
                actor = str(event.get("actor") or "主体")
                action = str(event.get("action") or "动作")
                obj = str(event.get("object") or "目标")
                result = str(event.get("result") or "状态改变")
                clone["visual_action"] = f"{actor}{action}{obj}，画面明确呈现：{result}。"
                clone["on_screen_text"] = result[:12]
                clone["causal_link"] = {
                    "depends_on_beat_id": str(beat.get("causal_link", {}).get("depends_on_beat_id") or ""),
                    "state_change": result,
                }
                clone["source_evidence"] = [
                    {
                        "source_file": "chapters/chapter_001/final.md",
                        "excerpt": str(event.get("source_excerpt") or "source")[:160],
                    }
                ]
                if offset > 0:
                    clone["audio"] = {"type": "silence", "speaker": "", "text": "", "delivery": "动作留白"}
                if actor in {"包裹", "海图碎页", "海面"}:
                    clone["camera"]["shot_size"] = "close_up"
                    clone["camera"]["focus"] = obj
                expanded.append(clone)
        return expanded

    def _dependency_index(self, beat: dict[str, Any], index: int) -> int:
        causal = beat.get("causal_link") if isinstance(beat.get("causal_link"), dict) else {}
        match = re.fullmatch(r"beat_(\d{3,})", str(causal.get("depends_on_beat_id") or ""))
        if not match:
            return 0 if index == 1 else index - 1
        value = int(match.group(1))
        return value if 0 < value < index else (0 if index == 1 else index - 1)

    def _fit_platform_duration(self, beats: list[dict[str, Any]], target: float) -> None:
        if not beats:
            return
        beats[0]["duration_sec"] = min(2.8, float(beats[0]["duration_sec"]))
        if len(beats) == 1:
            return
        remaining_target = max(1.2 * (len(beats) - 1), target - float(beats[0]["duration_sec"]))
        current = sum(float(beat["duration_sec"]) for beat in beats[1:])
        scale = remaining_target / current if current else 1.0
        for beat in beats[1:]:
            beat["duration_sec"] = round(max(1.2, min(6.0, float(beat["duration_sec"]) * scale)), 2)
        difference = round(target - sum(float(beat["duration_sec"]) for beat in beats), 2)
        beats[-1]["duration_sec"] = round(max(1.2, min(6.0, float(beats[-1]["duration_sec"]) + difference)), 2)

    def _ground_source_evidence(self, beats: list[dict[str, Any]]) -> None:
        source_cache: dict[str, str] = {}
        for beat in beats:
            for evidence in beat.get("source_evidence", []):
                if not isinstance(evidence, dict):
                    continue
                source_file = str(evidence.get("source_file") or "")
                excerpt = str(evidence.get("excerpt") or "").strip()
                if not source_file or not excerpt:
                    continue
                if source_file not in source_cache:
                    path = self.project_path(source_file)
                    source_cache[source_file] = read_text(path) if path.is_file() else ""
                source = source_cache[source_file]
                if excerpt in source:
                    continue
                core = excerpt.strip("“”‘’\"'，。！？；：、,.!?;: ")
                if core and core in source:
                    evidence["excerpt"] = core
                    continue
                candidates = [item.strip() for item in re.split(r"[\r\n]+|(?<=[。！？!?])", source) if item.strip()]
                normalized_excerpt = self._evidence_key(excerpt)
                scored = [
                    (SequenceMatcher(None, normalized_excerpt, self._evidence_key(candidate)).ratio(), candidate)
                    for candidate in candidates
                ]
                if scored:
                    score, candidate = max(scored, key=lambda item: item[0])
                    if score >= 0.45:
                        evidence["excerpt"] = candidate[:160]

    def _evidence_key(self, value: str) -> str:
        return re.sub(r"[\s“”‘’\"'，。！？；：、,.!?;:（）()\-—]", "", value)

    def _normalize_source_voice(self, beats: list[dict[str, Any]]) -> None:
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        for beat in beats:
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            if str(audio.get("type") or "") != "dialogue":
                continue
            text = str(audio.get("text") or "")
            segments = [item.strip() for item in re.findall(r"[^。！？!?]+[。！？!?]?", text) if item.strip()]
            quoted: list[str] = []
            narrative: list[str] = []
            for segment in segments:
                core = segment.strip("。！？!? ")
                positions = [match.start() for match in re.finditer(re.escape(core), chapter)] if core else []
                if positions and any(self._inside_source_quote(chapter, position) for position in positions):
                    quoted.append(segment)
                elif positions:
                    narrative.append(segment)
            if not quoted or not narrative:
                continue
            if str(beat.get("narrative_role") or "") == "cliffhanger":
                audio["type"] = "narration"
                audio["speaker"] = "旁白"
                audio["text"] = "".join(narrative)
            else:
                audio["text"] = "".join(quoted)

    def _inside_source_quote(self, source: str, position: int) -> bool:
        prefix = source[:position]
        if prefix.rfind("“") > prefix.rfind("”"):
            return True
        ascii_prefix = prefix.replace("\\\"", "")
        return ascii_prefix.count('"') % 2 == 1

    def _run_mock(
        self,
        chapter: str,
        adaptation: dict[str, Any],
        story_bible: dict[str, Any],
        character: dict[str, Any],
    ) -> dict[str, Any]:
        scenes = adaptation.get("adaptation_scenes")
        if not isinstance(scenes, list) or not scenes:
            raise VideoAgentError("adaptation_scene.json must contain adaptation_scenes.")
        scenes = [scene for scene in scenes if isinstance(scene, dict)]
        last_scene = scenes[-1]
        beats: list[dict[str, Any]] = []
        hook_text = self._first_spoken_line(last_scene.get("dialogue")) or self._clip(last_scene.get("action"), 44)
        beats.append(
            self._beat(
                1,
                last_scene,
                role="hook",
                duration=2.2,
                visual_action=self._clip(last_scene.get("action"), 110),
                audio_type="dialogue" if last_scene.get("dialogue") else "narration",
                speaker="苏岚" if last_scene.get("dialogue") else "旁白",
                audio_text=hook_text,
                shot_size="wide",
                movement="slow_pull_back",
            )
        )
        roles = ["world_rule", "conflict", "relationship", "escalation", "reveal"]
        for scene_index, scene in enumerate(scenes):
            role = roles[min(scene_index, len(roles) - 1)]
            beats.append(
                self._beat(
                    len(beats) + 1,
                    scene,
                    role=role,
                    duration=3.6,
                    visual_action=self._clip(scene.get("action"), 120),
                    audio_type="narration",
                    speaker="旁白",
                    audio_text=self._clip(scene.get("action"), 42),
                    shot_size="medium" if scene_index else "wide",
                    movement="slow_push_in",
                )
            )
            dialogue = self._first_spoken_line(scene.get("dialogue"))
            if dialogue:
                dialogue_role = "cliffhanger" if scene_index == len(scenes) - 1 else (
                    "relationship" if scene_index == 2 else "action" if scene_index == 1 else role
                )
                beats.append(
                    self._beat(
                        len(beats) + 1,
                        scene,
                        role=dialogue_role,
                        duration=2.8,
                        visual_action=self._clip(scene.get("camera") or scene.get("action"), 120),
                        audio_type="system" if scene_index == 0 else "dialogue",
                        speaker="系统" if scene_index == 0 else self._speaker_for_scene(scene_index),
                        audio_text=dialogue,
                        shot_size="close_up",
                        movement="subtle_push_in",
                    )
                )
        while len(beats) < 9:
            scene = scenes[(len(beats) - 1) % len(scenes)]
            beats.insert(
                -1,
                self._beat(
                    len(beats),
                    scene,
                    role="action",
                    duration=3.0,
                    visual_action=self._clip(scene.get("action"), 120),
                    audio_type="internal",
                    speaker="林昼",
                    audio_text=self._clip(scene.get("action"), 32),
                    shot_size="close_up" if len(beats) % 2 else "medium",
                    movement="subtle_push_in",
                ),
            )
        mock_scene_order = {
            str(scene.get("scene_id") or ""): scene_index
            for scene_index, scene in enumerate(scenes, start=1)
        }
        beats = [
            beats[0],
            *sorted(
                beats[1:],
                key=lambda item: mock_scene_order.get(str(item.get("source_scene_id") or ""), 999),
            ),
        ]
        mock_event_by_scene = {
            str(scene.get("scene_id") or ""): f"event_{scene_index:03d}"
            for scene_index, scene in enumerate(scenes, start=1)
        }
        for beat_index, beat in enumerate(beats, start=1):
            beat["beat_id"] = f"beat_{beat_index:03d}"
            beat["order"] = beat_index
            beat["source_event_ids"] = [mock_event_by_scene.get(str(beat.get("source_scene_id") or ""), "event_001")]
            beat["causal_link"]["depends_on_beat_id"] = (
                "" if beat_index in {1, 2} else f"beat_{beat_index - 1:03d}"
            )
        self._fit_duration(beats, self.target_duration_sec)
        beats[0]["duration_sec"] = min(2.8, float(beats[0]["duration_sec"]))
        dramatic_roles = ["world_rule", "conflict", "decision", "action", "relationship", "escalation", "reveal"]
        for beat_index, beat in enumerate(beats[1:-1]):
            beat["narrative_role"] = dramatic_roles[min(beat_index, len(dramatic_roles) - 1)]
        if len(beats) > 1:
            beats[-1]["narrative_role"] = "cliffhanger"
        premise = self._clip(story_bible.get("logline") or chapter.splitlines()[0], 180)
        return {
            "project_id": PROJECT_ID,
            "chapter_id": str(adaptation.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "target": {
                "platform": self.platform,
                "aspect_ratio": "9:16",
                "target_duration_sec": self.target_duration_sec,
                "content_mode": "dramatic_short",
                "audience": "Chinese fantasy and survival-fiction viewers",
            },
            "source_contract": {
                "premise": premise,
                "required_facts": [self._clip(scene.get("action"), 100) for scene in scenes],
                "selected_event_ids": list(
                    dict.fromkeys(
                        event_id
                        for beat in beats
                        for event_id in beat.get("source_event_ids", [])
                        if str(event_id)
                    )
                ),
                "forbidden_claims": [],
            },
            "hook": {"type": "cold_open", "text": hook_text, "payoff_beat_id": beats[-1]["beat_id"]},
            "beats": beats,
            "ending": {
                "type": "source_cliffhanger",
                "text": self._clip(last_scene.get("action"), 80),
                "open_question": "这条异常航路将把他们带向哪里？",
            },
        }

    def _beat(
        self,
        order: int,
        scene: dict[str, Any],
        *,
        role: str,
        duration: float,
        visual_action: str,
        audio_type: str,
        speaker: str,
        audio_text: str,
        shot_size: str,
        movement: str,
    ) -> dict[str, Any]:
        evidence_text = str(scene.get("dialogue") if audio_type in {"dialogue", "system"} else scene.get("action") or "").strip()
        evidence_text = evidence_text[:150]
        return {
            "beat_id": f"beat_{order:03d}",
            "order": order,
            "source_scene_id": str(scene.get("scene_id") or "unknown"),
            "source_event_ids": [f"event_{max(1, order):03d}"],
            "causal_link": {
                "depends_on_beat_id": "" if order == 1 else f"beat_{order - 1:03d}",
                "state_change": self._clip(visual_action, 72) or "状态发生变化",
            },
            "visual_strategy": "unique_action_frame" if role in {"conflict", "decision", "action", "reversal"} else "unique_state_change_frame",
            "requires_unique_frame": True,
            "narrative_role": role,
            "duration_sec": duration,
            "visual_action": visual_action,
            "on_screen_text": self._clip(audio_text, 28),
            "audio": {"type": audio_type, "speaker": speaker, "text": audio_text, "delivery": self._delivery(role)},
            "camera": {"shot_size": shot_size, "movement": movement, "focus": self._focus(scene)},
            "continuity": {
                "location": str(scene.get("location") or ""),
                "characters": [str(item) for item in scene.get("characters", [])],
                "props": [str(item) for item in scene.get("assets", []) if str(item).startswith("prop_")],
                "emotion": str(scene.get("emotion") or ""),
            },
            "source_evidence": [
                {"source_file": "chapters/chapter_001/adaptation_scene.json", "excerpt": evidence_text}
            ],
        }

    def _fit_duration(self, beats: list[dict[str, Any]], target: float) -> None:
        current = sum(float(beat["duration_sec"]) for beat in beats)
        if current <= 0:
            return
        scale = target / current
        for beat in beats:
            beat["duration_sec"] = round(max(1.2, min(6.0, float(beat["duration_sec"]) * scale)), 2)

    def _first_spoken_line(self, value: Any) -> str:
        text = str(value or "").strip()
        quoted = re.findall(r"[“\"]([^”\"]+)[”\"]", text)
        return self._clip(quoted[0] if quoted else text, 42)

    def _speaker_for_scene(self, scene_index: int) -> str:
        return {1: "秦骁", 2: "苏岚", 3: "登记员", 4: "苏岚"}.get(scene_index, "角色")

    def _delivery(self, role: str) -> str:
        return {
            "hook": "低声、凝重、立即制造悬念",
            "conflict": "短促、有压迫感",
            "action": "快、清晰、有动势",
            "cliffhanger": "克制、留有余味",
        }.get(role, "自然、简洁、口语化")

    def _focus(self, scene: dict[str, Any]) -> str:
        props = [str(item) for item in scene.get("assets", []) if str(item).startswith("prop_")]
        return props[0] if props else "main_character_action"

    def _clip(self, value: Any, limit: int) -> str:
        text = re.sub(r"\s+", " ", str(value or "").strip())
        return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
