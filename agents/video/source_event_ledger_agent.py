from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoAgentError, VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import read_text, utc_now


class SourceEventLedgerAgent(VideoBaseAgent):
    agent_name = "SourceEventLedgerAgent"
    stage_id = "source_event_ledger"
    input_files = [
        "chapters/chapter_001/final.md",
        "chapters/chapter_001/adaptation_scene.json",
    ]
    output_files = ["video_mvp/source_event_ledger.json"]

    def run(self) -> dict[str, Any]:
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        adaptation = self.read_project_json("chapters/chapter_001/adaptation_scene.json")
        ledger = self._mock_ledger(chapter, adaptation) if self.use_mock else self._llm_ledger(chapter, adaptation)
        self._ground_excerpts(ledger, chapter)
        self._normalize_ids(ledger)
        if not self.use_mock:
            atomicity_failures = self._atomicity_failures(ledger)
            if atomicity_failures:
                ledger = self._revise_llm_ledger(chapter, adaptation, ledger, atomicity_failures)
                self._ground_excerpts(ledger, chapter)
                self._normalize_ids(ledger)
                remaining = self._atomicity_failures(ledger)
                if remaining:
                    raise VideoAgentError(
                        "Source event ledger still merges decisive state changes: " + "; ".join(remaining)
                    )
        ledger["project_id"] = PROJECT_ID
        ledger["chapter_id"] = str(adaptation.get("chapter_id") or "chapter_001")
        ledger["created_at"] = utc_now()
        ledger["source_file"] = "chapters/chapter_001/final.md"
        self.write_video_json("source_event_ledger.json", ledger)
        return ledger

    def revise(self, ledger: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
        if self.use_mock:
            return ledger
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        adaptation = self.read_project_json("chapters/chapter_001/adaptation_scene.json")
        schema = json.dumps(self.schema_data("source_event_ledger.schema.json"), ensure_ascii=False)
        prompt = "\n".join(
            [
                "Revise the full source event ledger so every grounded reviewer issue is fixed.",
                "Preserve correct events and constraints. Add missing atomic events in exact chronology and remove unsupported claims.",
                schema,
                "--- REVIEW ---",
                json.dumps(review, ensure_ascii=False, separators=(",", ":")),
                "--- CURRENT LEDGER ---",
                json.dumps(ledger, ensure_ascii=False, separators=(",", ":")),
                "--- SOURCE CHAPTER ---",
                chapter,
                "--- SCENE IDS ---",
                json.dumps(self._scene_index(adaptation), ensure_ascii=False, separators=(",", ":")),
            ]
        )
        revised = self.call_llm_json_with_schema(
            self.prompt_text("source_event_ledger_prompt.md"),
            prompt,
            "source_event_ledger.schema.json",
        )
        self._ground_excerpts(revised, chapter)
        self._normalize_ids(revised)
        remaining = self._atomicity_failures(revised)
        if remaining:
            revised = self._revise_llm_ledger(chapter, adaptation, revised, remaining)
            self._ground_excerpts(revised, chapter)
            self._normalize_ids(revised)
        revised["project_id"] = PROJECT_ID
        revised["chapter_id"] = str(adaptation.get("chapter_id") or "chapter_001")
        revised["created_at"] = utc_now()
        revised["source_file"] = "chapters/chapter_001/final.md"
        revised["revision_of"] = str(ledger.get("created_at") or "initial")
        self.write_video_json("source_event_ledger.json", revised)
        return revised

    def _llm_ledger(self, chapter: str, adaptation: dict[str, Any]) -> dict[str, Any]:
        schema = json.dumps(self.schema_data("source_event_ledger.schema.json"), ensure_ascii=False)
        prompt = "\n".join(
            [
                "Build the exact source event ledger. Keep event strings concise.",
                schema,
                "--- SOURCE CHAPTER ---",
                chapter,
                "--- ADAPTATION SCENE IDS (use only for scene_id mapping) ---",
                json.dumps(self._scene_index(adaptation), ensure_ascii=False, separators=(",", ":")),
            ]
        )
        return self.call_llm_json_with_schema(
            self.prompt_text("source_event_ledger_prompt.md"),
            prompt,
            "source_event_ledger.schema.json",
        )

    def _revise_llm_ledger(
        self,
        chapter: str,
        adaptation: dict[str, Any],
        ledger: dict[str, Any],
        failures: list[str],
    ) -> dict[str, Any]:
        schema = json.dumps(self.schema_data("source_event_ledger.schema.json"), ensure_ascii=False)
        prompt = "\n".join(
            [
                "Revise the event ledger so every listed merged physical state change is split into chronological atomic events.",
                "Preserve all facts, evidence, unresolved states, and continuity constraints. Return the full corrected ledger.",
                schema,
                "--- ATOMICITY FAILURES ---",
                json.dumps(failures, ensure_ascii=False),
                "--- CURRENT LEDGER ---",
                json.dumps(ledger, ensure_ascii=False, separators=(",", ":")),
                "--- SOURCE CHAPTER ---",
                chapter,
                "--- SCENE IDS ---",
                json.dumps(self._scene_index(adaptation), ensure_ascii=False, separators=(",", ":")),
            ]
        )
        return self.call_llm_json_with_schema(
            self.prompt_text("source_event_ledger_prompt.md"),
            prompt,
            "source_event_ledger.schema.json",
        )

    def _atomicity_failures(self, ledger: dict[str, Any]) -> list[str]:
        decisive_tokens = [
            "拿走", "夺走", "扯走", "割断", "切断", "躲开", "避开", "抢走", "抓住",
            "翻出", "露出", "掉落", "落下", "归还", "递还", "交还", "攥牢", "捡起",
        ]
        failures: list[str] = []
        for event in ledger.get("events", []):
            if not isinstance(event, dict):
                continue
            action = str(event.get("action") or "")
            matched = [token for token in decisive_tokens if token in action]
            if len(matched) >= 2:
                failures.append(f"{event.get('event_id')}: {action} ({', '.join(matched)})")
        return failures

    def _mock_ledger(self, chapter: str, adaptation: dict[str, Any]) -> dict[str, Any]:
        scenes = [item for item in adaptation.get("adaptation_scenes", []) if isinstance(item, dict)]
        lines = [line.strip() for line in chapter.splitlines() if line.strip()]
        events = []
        for index, scene in enumerate(scenes, start=1):
            excerpt = next((line for line in lines if len(line) >= 8), lines[0] if lines else "source")
            events.append(
                {
                    "event_id": f"event_{index:03d}",
                    "order": index,
                    "scene_id": str(scene.get("scene_id") or f"scene_{index:03d}"),
                    "actor": "source characters",
                    "action": str(scene.get("action") or "source event"),
                    "object": "",
                    "recipient": "",
                    "result": str(scene.get("emotion") or "state changes"),
                    "source_excerpt": excerpt[:300],
                    "importance": "critical",
                }
            )
        return {
            "project_id": PROJECT_ID,
            "chapter_id": str(adaptation.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "source_file": "chapters/chapter_001/final.md",
            "events": events,
            "continuity_constraints": [],
            "unresolved_states": ["The chapter ending remains unresolved."],
            "strongest_hooks": [
                {
                    "source_excerpt": events[-1]["source_excerpt"] if events else "source",
                    "hook_value": "Latest unresolved source moment.",
                }
            ],
        }

    def _scene_index(self, adaptation: dict[str, Any]) -> list[dict[str, str]]:
        return [
            {"scene_id": str(scene.get("scene_id") or ""), "summary": str(scene.get("action") or "")}
            for scene in adaptation.get("adaptation_scenes", [])
            if isinstance(scene, dict)
        ]

    def _ground_excerpts(self, ledger: dict[str, Any], chapter: str) -> None:
        records: list[dict[str, Any]] = []
        factual_records = [item for item in ledger.get("events", []) if isinstance(item, dict)]
        factual_records.extend(item for item in ledger.get("continuity_constraints", []) if isinstance(item, dict))
        records.extend(factual_records)
        records.extend(item for item in ledger.get("strongest_hooks", []) if isinstance(item, dict))
        lines = [line.strip() for line in chapter.splitlines() if line.strip()]
        candidates = list(lines)
        candidates.extend(
            f"{lines[index]}\n\n{lines[index + 1]}"
            for index in range(len(lines) - 1)
            if len(lines[index]) + len(lines[index + 1]) + 2 <= 300
        )
        for record in records:
            excerpt = str(record.get("source_excerpt") or "").strip()
            if excerpt in chapter:
                continue
            core = excerpt.strip("“”‘’\"'，。！？；：、,.!?;: ")
            if core and core in chapter:
                record["source_excerpt"] = core[:300]
                continue
            key = self._key(excerpt)
            scored = [(SequenceMatcher(None, key, self._key(line)).ratio(), line) for line in candidates]
            if not scored:
                raise VideoAgentError("Source event ledger contains no groundable evidence.")
            score, line = max(scored, key=lambda item: item[0])
            if score < 0.4:
                raise VideoAgentError(f"Source event evidence is not grounded: {excerpt[:80]}")
            record["source_excerpt"] = line[:300]
        for record in factual_records:
            query = self._record_query(record)
            current = str(record.get("source_excerpt") or "")
            scored = [(self._support_score(query, candidate), candidate) for candidate in candidates]
            best_score, best = max(scored, key=lambda item: item[0])
            current_score = self._support_score(query, current)
            if best_score >= 0.28 and best_score >= current_score + 0.08:
                record["source_excerpt"] = best[:300]

    def _normalize_ids(self, ledger: dict[str, Any]) -> None:
        events = [item for item in ledger.get("events", []) if isinstance(item, dict)]
        for index, event in enumerate(events, start=1):
            event["event_id"] = f"event_{index:03d}"
            event["order"] = index
        constraints = [item for item in ledger.get("continuity_constraints", []) if isinstance(item, dict)]
        for index, constraint in enumerate(constraints, start=1):
            constraint["constraint_id"] = f"constraint_{index:03d}"
        ledger["events"] = events
        ledger["continuity_constraints"] = constraints

    def _key(self, value: str) -> str:
        return re.sub(r"[\s“”‘’\"'，。！？；：、,.!?;:（）()\-—]", "", value)

    def _record_query(self, record: dict[str, Any]) -> str:
        if "statement" in record:
            return str(record.get("statement") or "")
        return "".join(
            str(record.get(field) or "")
            for field in ["actor", "action", "object", "recipient", "result"]
        )

    def _support_score(self, query: str, candidate: str) -> float:
        query_key = self._key(query)
        candidate_key = self._key(candidate)
        if not query_key or not candidate_key:
            return 0.0
        sequence = SequenceMatcher(None, query_key, candidate_key).ratio()
        query_chars = set(query_key)
        overlap = len(query_chars.intersection(candidate_key)) / max(1, len(query_chars))
        return sequence * 0.55 + overlap * 0.45
