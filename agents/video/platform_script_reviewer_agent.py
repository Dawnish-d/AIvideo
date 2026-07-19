from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import read_text, utc_now


class PlatformScriptReviewerAgent(VideoBaseAgent):
    agent_name = "PlatformScriptReviewerAgent"
    stage_id = "platform_script_review"
    input_files = [
        "video_mvp/platform_script.json",
        "video_mvp/source_event_ledger.json",
        "chapters/chapter_001/final.md",
        "chapters/chapter_001/adaptation_scene.json",
    ]
    output_files = ["video_mvp/platform_script_review.json"]

    def run(self) -> dict[str, Any]:
        script = self.read_video_json("platform_script.json")
        sources = {
            "chapters/chapter_001/final.md": read_text(self.project_path("chapters/chapter_001/final.md")),
            "chapters/chapter_001/adaptation_scene.json": read_text(
                self.project_path("chapters/chapter_001/adaptation_scene.json")
            ),
        }
        beats = script.get("beats") if isinstance(script.get("beats"), list) else []
        ledger = self.read_video_json("source_event_ledger.json") if self.video_path("source_event_ledger.json").is_file() else {}
        events = [item for item in ledger.get("events", []) if isinstance(item, dict)]
        event_by_id = {str(item.get("event_id")): item for item in events if item.get("event_id")}
        checks: list[dict[str, Any]] = []
        self._check(checks, bool(beats), "beats_exist", "high", "The script contains executable beats.")
        self._check(
            checks,
            bool(beats and beats[0].get("narrative_role") == "hook" and float(beats[0].get("duration_sec", 99)) <= 3),
            "opening_hook",
            "high",
            "The first beat is a hook no longer than three seconds.",
        )
        target = float(script.get("target", {}).get("target_duration_sec") or 0)
        total = round(sum(float(beat.get("duration_sec") or 0) for beat in beats if isinstance(beat, dict)), 2)
        duration_ok = target > 0 and abs(total - target) <= max(3.0, target * 0.15)
        self._check(checks, duration_ok, "duration_fit", "medium", f"Planned duration {total:.2f}s fits target {target:.2f}s.")
        roles = {str(beat.get("narrative_role")) for beat in beats if isinstance(beat, dict)}
        required_role_groups = [
            {"hook"},
            {"world_rule", "setup"},
            {"conflict"},
            {"decision", "action", "reversal"},
            {"relationship"},
            {"escalation", "reveal"},
            {"cliffhanger"},
        ]
        role_ok = all(group & roles for group in required_role_groups)
        self._check(checks, role_ok, "dramatic_progression", "high", "The beats cover a complete causal dramatic progression.")
        audio_types = [str(beat.get("audio", {}).get("type")) for beat in beats if isinstance(beat, dict)]
        spoken = [kind for kind in audio_types if kind in {"dialogue", "system", "internal"}]
        dialogue_ratio = len(spoken) / len(beats) if beats else 0
        self._check(
            checks,
            dialogue_ratio >= 0.25,
            "character_voice",
            "medium",
            "At least a quarter of beats use character, system, or internal voice rather than summary narration.",
        )
        narrative_bridge_failures = self._narrative_bridge_failures(beats)
        self._check(
            checks,
            not narrative_bridge_failures,
            "audio_causal_bridges",
            "high",
            "No causal action sequence leaves the viewer without spoken guidance for more than two beats or six seconds.",
            details=narrative_bridge_failures,
        )
        evidence_failures = []
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            for evidence in beat.get("source_evidence", []):
                if not isinstance(evidence, dict):
                    evidence_failures.append(str(beat.get("beat_id")))
                    continue
                source = sources.get(str(evidence.get("source_file")))
                excerpt = str(evidence.get("excerpt") or "").strip()
                if not source or not excerpt or not self._evidence_matches(source, excerpt):
                    evidence_failures.append(str(beat.get("beat_id")))
        self._check(
            checks,
            not evidence_failures,
            "source_grounding",
            "high",
            "Every beat has an exact source excerpt.",
            details=sorted(set(evidence_failures)),
        )
        visual_ok = all(
            isinstance(beat, dict) and len(str(beat.get("visual_action") or "").strip()) >= 4 for beat in beats
        )
        self._check(checks, visual_ok, "filmable_actions", "high", "Every beat specifies a visible action.")
        orders = [beat.get("order") for beat in beats if isinstance(beat, dict)]
        self._check(checks, orders == list(range(1, len(orders) + 1)), "beat_order", "medium", "Beat order is contiguous.")
        selected_event_ids = [
            str(item) for item in script.get("source_contract", {}).get("selected_event_ids", []) if str(item)
        ]
        covered_event_ids = {
            str(event_id)
            for beat in beats
            if isinstance(beat, dict)
            for event_id in beat.get("source_event_ids", [])
            if str(event_id)
        }
        unknown_event_ids = sorted((set(selected_event_ids) | covered_event_ids) - set(event_by_id))
        missing_selected_events = [event_id for event_id in selected_event_ids if event_id not in covered_event_ids]
        self._check(
            checks,
            bool(selected_event_ids) and not unknown_event_ids and not missing_selected_events,
            "source_event_spine",
            "high",
            "Every selected source event exists in the ledger and is dramatized by at least one beat.",
            details=[
                *[f"unknown: {item}" for item in unknown_event_ids],
                *[f"not dramatized: {item}" for item in missing_selected_events],
            ],
        )
        causal_failures = self._causal_link_failures(beats, script)
        self._check(
            checks,
            not causal_failures,
            "causal_links",
            "high",
            "Every non-reset beat names an earlier on-screen cause and a concrete state change.",
            details=causal_failures,
        )
        chronology_failures = self._event_chronology_failures(beats, event_by_id, script)
        self._check(
            checks,
            not chronology_failures,
            "source_event_chronology",
            "high",
            "After an optional cold open, source events remain chronological.",
            details=chronology_failures,
        )
        atomic_failures, visual_proof_failures = self._decisive_action_failures(beats, event_by_id)
        self._check(
            checks,
            not atomic_failures,
            "atomic_action_chain",
            "high",
            "Each decisive physical state change receives its own beat.",
            details=atomic_failures,
        )
        self._check(
            checks,
            not visual_proof_failures,
            "decisive_action_visual_proof",
            "high",
            "Possession, danger, reveal, and handoff changes require a unique visual frame.",
            details=visual_proof_failures,
        )
        forbidden = [str(item) for item in script.get("source_contract", {}).get("forbidden_claims", []) if str(item)]
        script_text = "\n".join(
            str(value)
            for beat in beats
            if isinstance(beat, dict)
            for value in [beat.get("visual_action"), beat.get("on_screen_text"), beat.get("audio", {}).get("text")]
        )
        violations = [claim for claim in forbidden if claim in script_text]
        self._check(
            checks,
            not violations,
            "forbidden_claims",
            "high",
            "The script does not introduce explicitly forbidden outcomes.",
            details=violations,
        )
        combined_sources = "\n".join(sources.values())
        high_risk_completion_phrases = ["凭证到手", "资格到手", "条件齐了", "已经正式", "正式加入", "彻底击败"]
        conditional_suffixes = ["才", "才能", "才可", "才会", "方可", "才放行"]
        unsupported_completion = [
            phrase
            for phrase in high_risk_completion_phrases
            if phrase in script_text
            and phrase not in combined_sources
            and not any(f"{phrase}{suffix}" in script_text for suffix in conditional_suffixes)
        ]
        self._check(
            checks,
            not unsupported_completion,
            "unsupported_completion_language",
            "high",
            "Completion language must not turn an unresolved source goal into a finished outcome.",
            details=unsupported_completion,
        )
        chapter = sources["chapters/chapter_001/final.md"]
        dialogue_attribution_failures = self._dialogue_attribution_failures(beats, chapter)
        self._check(
            checks,
            not dialogue_attribution_failures,
            "dialogue_source_attribution",
            "high",
            "Character dialogue must come from source dialogue, not quoted narrative prose.",
            details=dialogue_attribution_failures,
        )
        unnatural_voice = self._unnatural_voice_failures(beats)
        self._check(
            checks,
            not unnatural_voice,
            "natural_voice_attribution",
            "high",
            "Internal and narration voice must use a natural point of view.",
            details=unnatural_voice,
        )
        speech_timing_failures = self._speech_timing_failures(beats)
        self._check(
            checks,
            not speech_timing_failures,
            "spoken_duration_fit",
            "high",
            "Spoken text must fit its planned beat duration at a natural Chinese delivery rate.",
            details=speech_timing_failures,
        )
        continuity_failures = self._continuity_constraint_failures(script_text)
        self._check(
            checks,
            not continuity_failures,
            "source_continuity_constraints",
            "high",
            "Visible ownership and action-direction constraints must remain intact.",
            details=continuity_failures,
        )
        penalty = sum(
            (22 if item["severity"] == "high" else 10 if item["severity"] == "medium" else 4)
            for item in checks
            if item["status"] == "failed"
        )
        score = max(0, 100 - penalty)
        status = "passed" if score >= 80 and not any(
            item["status"] == "failed" and item["severity"] == "high" for item in checks
        ) else "failed"
        revision_brief = [item["message"] for item in checks if item["status"] == "failed"]
        review = {
            "project_id": str(script.get("project_id") or PROJECT_ID),
            "chapter_id": str(script.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "status": status,
            "score": score,
            "metrics": {
                "beat_count": len(beats),
                "planned_duration_sec": total,
                "target_duration_sec": target,
                "character_voice_ratio": round(dialogue_ratio, 3),
                "source_evidence_failures": len(set(evidence_failures)),
                "spoken_duration_failures": len(speech_timing_failures),
                "selected_event_count": len(selected_event_ids),
                "covered_event_count": len(covered_event_ids),
                "causal_link_failures": len(causal_failures),
                "visual_proof_failures": len(visual_proof_failures),
                "audio_bridge_failures": len(narrative_bridge_failures),
            },
            "checks": checks,
            "revision_brief": revision_brief,
        }
        self.write_video_json("platform_script_review.json", review)
        return review

    def _evidence_matches(self, source: str, excerpt: str) -> bool:
        if excerpt in source:
            return True
        stripped = excerpt.strip().strip("“”‘’\"'，。！？；：、,.!?;: ").strip()
        return bool(stripped and stripped in source)

    def _dialogue_attribution_failures(self, beats: list[Any], chapter: str) -> list[str]:
        failures: list[str] = []
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            if str(audio.get("type") or "") != "dialogue":
                continue
            text = str(audio.get("text") or "")
            sentences = [item.strip() for item in re.split(r"[。！？，,!?]", text) if len(item.strip()) >= 4]
            for sentence in sentences:
                positions = [match.start() for match in re.finditer(re.escape(sentence), chapter)]
                if positions and not any(self._inside_source_quote(chapter, position) for position in positions):
                    failures.append(f"{beat.get('beat_id')}: {sentence}")
        return failures

    def _inside_source_quote(self, source: str, position: int) -> bool:
        prefix = source[:position]
        chinese_open = prefix.rfind("“")
        chinese_close = prefix.rfind("”")
        if chinese_open > chinese_close:
            return True
        ascii_prefix = prefix.replace("\\\"", "")
        return ascii_prefix.count('"') % 2 == 1

    def _unnatural_voice_failures(self, beats: list[Any]) -> list[str]:
        failures: list[str] = []
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            audio_type = str(audio.get("type") or "")
            speaker = str(audio.get("speaker") or "").strip()
            text = str(audio.get("text") or "").strip()
            if not speaker or speaker in {"旁白", "叙述", "系统"}:
                if audio_type == "internal":
                    failures.append(f"{beat.get('beat_id')}: internal voice has no character speaker")
                continue
            if audio_type == "narration":
                failures.append(f"{beat.get('beat_id')}: character voice is labeled as narration")
            elif audio_type == "internal" and text.startswith(speaker):
                failures.append(f"{beat.get('beat_id')}: {speaker} uses third-person self-reference")
        return failures

    def _continuity_constraint_failures(self, script_text: str) -> list[str]:
        ledger_path = self.video_path("source_event_ledger.json")
        if not ledger_path.is_file():
            return []
        ledger = self.read_video_json("source_event_ledger.json")
        failures: list[str] = []
        return_verbs = ["递还", "归还", "交还", "还给"]
        for item in ledger.get("continuity_constraints", []):
            if not isinstance(item, dict) or item.get("type") not in {"ownership", "action_direction"}:
                continue
            statement = str(item.get("statement") or "")
            if not any(verb in statement for verb in return_verbs):
                continue
            object_match = re.search(r"把([^，。]{1,12}?)(?:递还|归还|交还|还给)", statement)
            object_name = object_match.group(1).strip() if object_match else ""
            if object_name and object_name in script_text and not any(verb in script_text for verb in return_verbs):
                failures.append(statement)
        return failures

    def _speech_timing_failures(self, beats: list[Any]) -> list[str]:
        failures: list[str] = []
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            if str(audio.get("type") or "") == "silence":
                continue
            text = str(audio.get("text") or "").strip()
            if not text:
                continue
            duration = float(beat.get("duration_sec") or 0)
            estimated = self._estimated_speech_duration(text)
            if duration <= 0 or estimated > duration + 0.45:
                failures.append(
                    f"{beat.get('beat_id')}: estimated {estimated:.2f}s exceeds {duration:.2f}s ({len(text)} chars)"
                )
        return failures

    def _estimated_speech_duration(self, text: str) -> float:
        spoken_units = len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", text))
        pauses = len(re.findall(r"[，、；：,.]", text)) * 0.08 + len(re.findall(r"[。！？!?]", text)) * 0.16
        return spoken_units / 4.0 + pauses

    def _narrative_bridge_failures(self, beats: list[Any]) -> list[str]:
        """Reject long silent runs that make a causal montage unreadable on first viewing."""
        failures: list[str] = []
        silent_run: list[dict[str, Any]] = []

        def flush() -> None:
            if not silent_run:
                return
            duration = sum(float(item.get("duration_sec") or 0) for item in silent_run)
            roles = {str(item.get("narrative_role") or "") for item in silent_run}
            causal_roles = {"decision", "action", "reversal", "escalation", "reveal", "relationship"}
            if roles & causal_roles and (len(silent_run) > 2 or duration > 6.0):
                first = str(silent_run[0].get("beat_id") or "unknown")
                last = str(silent_run[-1].get("beat_id") or "unknown")
                failures.append(f"{first}..{last}: {len(silent_run)} silent beats / {duration:.2f}s")
            silent_run.clear()

        for beat in beats:
            if not isinstance(beat, dict):
                flush()
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            audio_type = str(audio.get("type") or "")
            text = str(audio.get("text") or "").strip()
            if audio_type == "silence" or not text:
                silent_run.append(beat)
            else:
                flush()
        flush()
        return failures

    def _causal_link_failures(self, beats: list[Any], script: dict[str, Any]) -> list[str]:
        failures: list[str] = []
        beat_ids = [str(beat.get("beat_id")) for beat in beats if isinstance(beat, dict)]
        position = {beat_id: index for index, beat_id in enumerate(beat_ids)}
        cold_open = str(script.get("hook", {}).get("type") or "") == "cold_open"
        vague_changes = {"", "状态发生变化", "state changes", "情况变化", "继续推进"}
        for index, beat in enumerate(beats):
            if not isinstance(beat, dict):
                continue
            beat_id = str(beat.get("beat_id") or f"beat_{index + 1:03d}")
            causal = beat.get("causal_link") if isinstance(beat.get("causal_link"), dict) else {}
            depends_on = str(causal.get("depends_on_beat_id") or "")
            state_change = str(causal.get("state_change") or "").strip()
            if state_change.lower() in vague_changes or len(state_change) < 2:
                failures.append(f"{beat_id}: missing concrete state change")
            reset_allowed = index == 0 or (cold_open and index == 1)
            if not depends_on:
                if not reset_allowed:
                    failures.append(f"{beat_id}: no earlier cause")
                continue
            if depends_on not in position or position[depends_on] >= index:
                failures.append(f"{beat_id}: invalid earlier cause {depends_on}")
        return failures

    def _event_chronology_failures(
        self,
        beats: list[Any],
        event_by_id: dict[str, dict[str, Any]],
        script: dict[str, Any],
    ) -> list[str]:
        failures: list[str] = []
        start = 1 if self._has_cold_open(beats, event_by_id, script) else 0
        previous_order = -1
        for beat in beats[start:]:
            if not isinstance(beat, dict):
                continue
            orders = [
                int(event_by_id[event_id].get("order") or 0)
                for event_id in beat.get("source_event_ids", [])
                if str(event_id) in event_by_id
            ]
            if not orders:
                continue
            current = min(orders)
            if current < previous_order:
                failures.append(f"{beat.get('beat_id')}: event order {current} follows {previous_order}")
            previous_order = max(previous_order, max(orders))
        return failures

    def _decisive_action_failures(
        self,
        beats: list[Any],
        event_by_id: dict[str, dict[str, Any]],
    ) -> tuple[list[str], list[str]]:
        atomic: list[str] = []
        visual: list[str] = []
        decisive_tokens = [
            "拿", "夺", "扯", "抢", "抓", "割", "切", "躲", "避", "砸", "落", "掉", "露出",
            "归还", "递还", "交还", "攥", "交给",
        ]
        unique_strategies = {"unique_action_frame", "unique_state_change_frame", "insert"}
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            decisive_ids: list[str] = []
            for event_id in beat.get("source_event_ids", []):
                event = event_by_id.get(str(event_id))
                if not event:
                    continue
                event_text = str(event.get("action") or "")
                if event.get("importance") == "critical" and any(token in event_text for token in decisive_tokens):
                    decisive_ids.append(str(event_id))
            if len(decisive_ids) > 1:
                atomic.append(f"{beat.get('beat_id')}: merged decisive events {', '.join(decisive_ids)}")
            if decisive_ids and (
                not bool(beat.get("requires_unique_frame"))
                or str(beat.get("visual_strategy") or "") not in unique_strategies
            ):
                visual.append(f"{beat.get('beat_id')}: {', '.join(decisive_ids)} lacks unique visual proof")
        return atomic, visual

    def _has_cold_open(
        self,
        beats: list[Any],
        event_by_id: dict[str, dict[str, Any]],
        script: dict[str, Any],
    ) -> bool:
        if str(script.get("hook", {}).get("type") or "") == "cold_open":
            return True
        if len(beats) < 2:
            return False
        orders: list[int] = []
        for beat in beats[:2]:
            if not isinstance(beat, dict):
                return False
            beat_orders = [
                int(event_by_id[str(event_id)].get("order") or 0)
                for event_id in beat.get("source_event_ids", [])
                if str(event_id) in event_by_id
            ]
            if not beat_orders:
                return False
            orders.append(min(beat_orders))
        return orders[0] > orders[1]

    def _check(
        self,
        checks: list[dict[str, Any]],
        passed: bool,
        name: str,
        severity: str,
        message: str,
        *,
        details: list[str] | None = None,
    ) -> None:
        checks.append(
            {
                "name": name,
                "status": "passed" if passed else "failed",
                "severity": severity,
                "message": message,
                "details": details or [],
            }
        )
