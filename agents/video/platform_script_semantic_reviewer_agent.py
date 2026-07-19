from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import read_text, utc_now


class PlatformScriptSemanticReviewerAgent(VideoBaseAgent):
    agent_name = "PlatformScriptSemanticReviewerAgent"
    stage_id = "platform_script_semantic_review"
    input_files = [
        "video_mvp/platform_script.json",
        "video_mvp/source_event_ledger.json",
        "chapters/chapter_001/final.md",
        "chapters/chapter_001/adaptation_scene.json",
        "story_bible.json",
    ]
    output_files = ["video_mvp/platform_script_semantic_review.json"]

    def run(self) -> dict[str, Any]:
        script = self.read_video_json("platform_script.json")
        if self.use_mock:
            review = {
                "project_id": str(script.get("project_id") or PROJECT_ID),
                "chapter_id": str(script.get("chapter_id") or "chapter_001"),
                "created_at": utc_now(),
                "status": "passed",
                "score": 100,
                "summary": "Mock semantic review passed for deterministic pipeline validation.",
                "issues": [],
                "strengths": ["Source-grounded mock beats are available for downstream tests."],
            }
        else:
            review = self._run_llm(script)
            review["issues"] = self._traceable_issues(review.get("issues", []), script)
            if review["issues"]:
                adjudication = self._adjudicate(script, review["issues"])
                decisions = adjudication.get("decisions", [])
                invalid_indices = {
                    int(item.get("issue_index"))
                    for item in decisions
                    if isinstance(item, dict) and item.get("valid") is False
                }
                review["adjudication"] = decisions
                review["issues"] = [
                    item for index, item in enumerate(review["issues"]) if index not in invalid_indices
                ]
            review["project_id"] = str(script.get("project_id") or PROJECT_ID)
            review["chapter_id"] = str(script.get("chapter_id") or "chapter_001")
            review["created_at"] = utc_now()
            high_issue = any(
                isinstance(item, dict) and item.get("severity") == "high" for item in review.get("issues", [])
            )
            penalty = sum(
                25 if item.get("severity") == "high" else 10 if item.get("severity") == "medium" else 3
                for item in review.get("issues", [])
                if isinstance(item, dict)
            )
            review["score"] = max(0, 100 - penalty)
            review["status"] = "passed" if review["score"] >= 85 and not high_issue else "failed"
            if not review["issues"]:
                review["summary"] = "All proposed semantic issues were rejected by independent adjudication; the script passed source-truth and storytelling review."
        self.write_video_json("platform_script_semantic_review.json", review)
        return review

    def _run_llm(self, script: dict[str, Any]) -> dict[str, Any]:
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        source_ledger = self.read_video_json("source_event_ledger.json")
        review_shape = {
            "status": "passed|failed",
            "score": "integer 0..100",
            "summary": "concise verdict",
            "issues": [
                {
                    "beat_id": "beat_001",
                    "severity": "high|medium|low",
                    "category": "factual_consistency|causal_logic|speaker_attribution|character_motivation|platform_hook|visual_storytelling|aesthetic_coherence|pacing",
                    "script_evidence": "exact substring copied from the proposed beat",
                    "problem": "specific problem",
                    "source_evidence": "source-grounded evidence",
                    "required_change": "specific revision",
                }
            ],
            "strengths": ["specific strength"],
        }
        user_prompt = "\n".join(
            [
                "Audit this proposed platform script. Return one JSON object only.",
                "Use this compact output shape; issues may be an empty array:",
                json.dumps(review_shape, ensure_ascii=False, separators=(",", ":")),
                "--- COMPACT PROPOSED SCRIPT ---",
                json.dumps(self._compact_script(script), ensure_ascii=False, separators=(",", ":")),
                "--- SOURCE EVENT LEDGER (authoritative factual contract) ---",
                json.dumps(self._compact_ledger(source_ledger), ensure_ascii=False, separators=(",", ":")),
                "--- EXACT SOURCE WINDOWS AROUND PROPOSED EVIDENCE ---",
                self._evidence_pack(script, chapter),
            ]
        )
        return self.call_llm_json_with_schema(
            self.prompt_text("platform_script_semantic_reviewer_prompt.md"),
            user_prompt,
            "platform_script_semantic_review.schema.json",
        )

    def _traceable_issues(self, issues: Any, script: dict[str, Any]) -> list[dict[str, Any]]:
        beats = {
            str(beat.get("beat_id")): json.dumps(beat, ensure_ascii=False)
            for beat in script.get("beats", [])
            if isinstance(beat, dict)
        }
        traceable: list[dict[str, Any]] = []
        for item in issues if isinstance(issues, list) else []:
            if not isinstance(item, dict):
                continue
            beat_text = beats.get(str(item.get("beat_id") or ""), "")
            quote = str(item.get("script_evidence") or "").strip()
            if quote and self._trace_key(quote) in self._trace_key(beat_text):
                traceable.append(item)
        return traceable

    def _adjudicate(self, script: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, Any]:
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        prompt = "\n".join(
            [
                "Adjudicate every issue index. Return one decision for each index.",
                "--- COMPACT PROPOSED SCRIPT ---",
                json.dumps(self._compact_script(script), ensure_ascii=False, separators=(",", ":")),
                "--- PROPOSED REVIEW ISSUES ---",
                json.dumps(
                    [{"issue_index": index, **item} for index, item in enumerate(issues)],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                "--- EXACT SOURCE WINDOWS ---",
                self._evidence_pack(script, chapter),
            ]
        )
        return self.call_llm_json_with_schema(
            self.prompt_text("platform_script_issue_adjudicator_prompt.md"),
            prompt,
            "platform_script_issue_adjudication.schema.json",
        )

    def _trace_key(self, value: str) -> str:
        return re.sub(r"[\s“”‘’\"'，。！？；：、,.!?;:（）()\[\]{}<>《》—\-]", "", value)

    def _compact_script(self, script: dict[str, Any]) -> dict[str, Any]:
        beats: list[dict[str, Any]] = []
        for beat in script.get("beats", []):
            if not isinstance(beat, dict):
                continue
            audio = beat.get("audio") if isinstance(beat.get("audio"), dict) else {}
            evidence = beat.get("source_evidence") if isinstance(beat.get("source_evidence"), list) else []
            beats.append(
                {
                    "beat_id": beat.get("beat_id"),
                    "order": beat.get("order"),
                    "scene": beat.get("source_scene_id"),
                    "role": beat.get("narrative_role"),
                    "source_event_ids": beat.get("source_event_ids", []),
                    "causal_link": beat.get("causal_link", {}),
                    "visual_strategy": beat.get("visual_strategy"),
                    "requires_unique_frame": beat.get("requires_unique_frame"),
                    "seconds": beat.get("duration_sec"),
                    "visual": beat.get("visual_action"),
                    "screen": beat.get("on_screen_text"),
                    "audio_type": audio.get("type"),
                    "speaker": audio.get("speaker"),
                    "audio": audio.get("text"),
                    "shot": beat.get("camera", {}).get("shot_size") if isinstance(beat.get("camera"), dict) else "",
                    "movement": beat.get("camera", {}).get("movement") if isinstance(beat.get("camera"), dict) else "",
                    "evidence": [item.get("excerpt") for item in evidence if isinstance(item, dict)],
                }
            )
        return {
            "platform": script.get("target", {}).get("platform"),
            "target_seconds": script.get("target", {}).get("target_duration_sec"),
            "premise": script.get("source_contract", {}).get("premise"),
            "forbidden_claims": script.get("source_contract", {}).get("forbidden_claims", []),
            "hook": script.get("hook"),
            "beats": beats,
            "ending": script.get("ending"),
        }

    def _compact_ledger(self, ledger: dict[str, Any]) -> dict[str, Any]:
        constraints = [
            {
                "type": item.get("type"),
                "statement": item.get("statement"),
                "evidence": item.get("source_excerpt"),
            }
            for item in ledger.get("continuity_constraints", [])
            if isinstance(item, dict)
        ]
        return {
            "constraints": constraints,
            "unresolved": ledger.get("unresolved_states", []),
            "hooks": ledger.get("strongest_hooks", []),
        }

    def _adaptation_summary(self, adaptation: dict[str, Any]) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        for scene in adaptation.get("adaptation_scenes", []):
            if not isinstance(scene, dict):
                continue
            summaries.append(
                {
                    "scene_id": scene.get("scene_id"),
                    "location": scene.get("location"),
                    "action": scene.get("action"),
                    "dialogue": scene.get("dialogue"),
                    "emotion": scene.get("emotion"),
                }
            )
        return summaries

    def _evidence_pack(self, script: dict[str, Any], chapter: str) -> str:
        intervals: list[tuple[int, int]] = []
        for beat in script.get("beats", []):
            if not isinstance(beat, dict):
                continue
            evidence = beat.get("source_evidence") if isinstance(beat.get("source_evidence"), list) else []
            for item in evidence:
                if not isinstance(item, dict) or not str(item.get("source_file") or "").endswith("final.md"):
                    continue
                excerpt = str(item.get("excerpt") or "").strip()
                position = chapter.find(excerpt)
                if position < 0:
                    core = excerpt.strip("“”‘’\"'，。！？；：、,.!?;: ")
                    position = chapter.find(core) if core else -1
                    excerpt = core
                if position >= 0:
                    intervals.append((max(0, position - 800), min(len(chapter), position + len(excerpt) + 800)))
        if not intervals:
            return chapter[:12000]
        intervals.sort()
        merged: list[list[int]] = []
        for start, end in intervals:
            if merged and start <= merged[-1][1] + 120:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        windows = []
        for index, (start, end) in enumerate(merged, start=1):
            excerpt = re.sub(r"\n{3,}", "\n\n", chapter[start:end].strip())
            windows.append(f"[source_window_{index}]\n{excerpt}")
        return "\n\n".join(windows)
