from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now


class ColdAudienceReviewerAgent(VideoBaseAgent):
    """Review comprehension without access to the novel or adaptation metadata."""

    agent_name = "ColdAudienceReviewerAgent"
    stage_id = "cold_audience_review"
    input_files = ["video_mvp/platform_script.json"]
    output_files = ["video_mvp/cold_audience_review.json"]

    def run(self) -> dict[str, Any]:
        script = self.read_video_json("platform_script.json")
        review = self._mock_review(script) if self.use_mock else self._run_llm(script)
        review["issues"] = self._traceable_issues(review.get("issues", []), script)
        review["project_id"] = str(script.get("project_id") or PROJECT_ID)
        review["chapter_id"] = str(script.get("chapter_id") or "chapter_001")
        review["created_at"] = utc_now()
        answers = review.get("audience_answers") if isinstance(review.get("audience_answers"), dict) else {}
        missing = [
            key
            for key in ["protagonist", "setting", "immediate_goal", "stakes", "obstacle", "tactic", "outcome"]
            if len(str(answers.get(key) or "").strip()) < 2
        ]
        issues = [item for item in review.get("issues", []) if isinstance(item, dict)]
        if int(review.get("open_loop_count") or 0) > 1 and not any(
            item.get("category") == "open_loop_overload" for item in issues
        ):
            issues.append(
                {
                    "beat_id": str(script.get("beats", [{}])[-1].get("beat_id") or "ending"),
                    "severity": "high",
                    "category": "open_loop_overload",
                    "script_evidence": str(script.get("ending", {}).get("text") or "ending"),
                    "problem": "The short ends with more than one unresolved major question.",
                    "required_change": "Pay off the current episode promise and retain only one next question.",
                }
            )
        if missing:
            issues.append(
                {
                    "beat_id": "overall",
                    "severity": "high",
                    "category": "missing_context",
                    "script_evidence": "audience_answers",
                    "problem": "A cold viewer cannot answer: " + ", ".join(missing),
                    "required_change": "Teach these facts on screen before the main action chain.",
                }
            )
        review["issues"] = issues
        penalty = sum(
            25 if item.get("severity") == "high" else 10 if item.get("severity") == "medium" else 3
            for item in issues
        )
        score = max(0, 100 - penalty)
        high_issue = any(item.get("severity") == "high" for item in issues)
        review["score"] = score
        review["status"] = "passed" if score >= 85 and not high_issue else "failed"
        self.write_video_json("cold_audience_review.json", review)
        return review

    def _run_llm(self, script: dict[str, Any]) -> dict[str, Any]:
        compact = self._compact_view(script)
        prompt = "\n".join(
            [
                "Review this video as a cold audience member. You may use only this supplied screen information.",
                json.dumps(compact, ensure_ascii=False, separators=(",", ":")),
            ]
        )
        return self.call_llm_json_with_schema(
            self.prompt_text("cold_audience_reviewer_prompt.md"),
            prompt,
            "cold_audience_review.schema.json",
        )

    def _mock_review(self, script: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "passed",
            "score": 100,
            "summary": "Mock cold-audience review passed for deterministic workflow coverage.",
            "audience_answers": {
                "protagonist": "The visible protagonist",
                "setting": "The visible setting",
                "immediate_goal": "The stated immediate goal",
                "stakes": "The stated failure consequence",
                "obstacle": "The visible antagonist or obstacle",
                "tactic": "The visible tactic",
                "outcome": "The visible result",
                "unresolved_question": "The single next question",
            },
            "open_loop_count": 1,
            "issues": [],
            "strengths": ["The mock script exposes a complete comprehension contract."],
        }

    def _compact_view(self, script: dict[str, Any]) -> dict[str, Any]:
        beats = []
        for beat in script.get("beats", []):
            if not isinstance(beat, dict):
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            beats.append(
                {
                    "beat_id": beat.get("beat_id"),
                    "seconds": beat.get("duration_sec"),
                    "visible_action": beat.get("visual_action"),
                    "on_screen_text": beat.get("on_screen_text"),
                    "audio_type": audio.get("type"),
                    "speaker_label": audio.get("speaker"),
                    "spoken_text": audio.get("text"),
                }
            )
        return {"hook": script.get("hook"), "beats": beats, "ending": script.get("ending")}

    def _traceable_issues(self, issues: Any, script: dict[str, Any]) -> list[dict[str, Any]]:
        beat_text = {
            str(beat.get("beat_id")): json.dumps(beat, ensure_ascii=False)
            for beat in script.get("beats", [])
            if isinstance(beat, dict)
        }
        traceable: list[dict[str, Any]] = []
        for item in issues if isinstance(issues, list) else []:
            if not isinstance(item, dict):
                continue
            beat_id = str(item.get("beat_id") or "")
            evidence = str(item.get("script_evidence") or "").strip()
            if beat_id == "overall" or (
                evidence and self._key(evidence) in self._key(beat_text.get(beat_id, ""))
            ):
                traceable.append(item)
        return traceable

    def _key(self, value: str) -> str:
        return re.sub(r"[\s“”‘’\"'，。！？；：、,.!?;:（）()\[\]{}<>《》—\-]", "", value)
