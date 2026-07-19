from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import read_text, utc_now


class SourceEventLedgerReviewerAgent(VideoBaseAgent):
    agent_name = "SourceEventLedgerReviewerAgent"
    stage_id = "source_event_ledger_review"
    input_files = ["chapters/chapter_001/final.md", "video_mvp/source_event_ledger.json"]
    output_files = ["video_mvp/source_event_ledger_review.json"]

    def run(self) -> dict[str, Any]:
        chapter = read_text(self.project_path("chapters/chapter_001/final.md"))
        ledger = self.read_video_json("source_event_ledger.json")
        if self.use_mock:
            review = self._mock_review(ledger)
        else:
            schema = json.dumps(self.schema_data("source_event_ledger_review.schema.json"), ensure_ascii=False)
            windows = self._chapter_windows(chapter)
            raw_issues: list[dict[str, Any]] = []
            for index, window in enumerate(windows, start=1):
                prompt = "\n".join(
                    [
                        f"Audit source window {index} of {len(windows)} against the full proposed ledger.",
                        "Report only issues directly proven inside this window. Adjacent context overlap is intentional.",
                        schema,
                        "--- SOURCE WINDOW ---",
                        window,
                        "--- FULL PROPOSED LEDGER ---",
                        json.dumps(ledger, ensure_ascii=False, separators=(",", ":")),
                    ]
                )
                raw = self.call_llm_json_with_schema(
                    self.prompt_text("source_event_ledger_reviewer_prompt.md"),
                    prompt,
                    "source_event_ledger_review.schema.json",
                )
                raw_issues.extend(item for item in raw.get("issues", []) if isinstance(item, dict))
            review = self._normalize_review({"issues": raw_issues}, chapter, ledger)
            if review.get("issues"):
                adjudication = self._adjudicate(chapter, ledger, review["issues"])
                valid = {
                    int(item.get("issue_index"))
                    for item in adjudication.get("decisions", [])
                    if isinstance(item, dict) and item.get("valid") is True
                }
                review["issues"] = [
                    item for index, item in enumerate(review["issues"]) if index in valid
                ]
                review = self._rescore(review)
            existing = {
                (str(item.get("issue_type")), str(item.get("source_evidence")))
                for item in review.get("issues", [])
                if isinstance(item, dict)
            }
            local_issues = [
                *self._local_transfer_issues(chapter, ledger),
                *self._local_causal_trigger_issues(chapter, ledger),
            ]
            for issue in local_issues:
                key = (issue["issue_type"], issue["source_evidence"])
                if key not in existing:
                    review["issues"].append(issue)
            review = self._rescore(review)
        self.write_video_json("source_event_ledger_review.json", review)
        return review

    def _chapter_windows(self, chapter: str, max_chars: int = 2400, overlap_paragraphs: int = 2) -> list[str]:
        paragraphs = [item.strip() for item in chapter.splitlines() if item.strip()]
        if not paragraphs:
            return [chapter]
        windows: list[str] = []
        start = 0
        while start < len(paragraphs):
            end = start
            length = 0
            while end < len(paragraphs):
                addition = len(paragraphs[end]) + 2
                if end > start and length + addition > max_chars:
                    break
                length += addition
                end += 1
            windows.append("\n\n".join(paragraphs[start:end]))
            if end >= len(paragraphs):
                break
            start = max(start + 1, end - overlap_paragraphs)
        return windows

    def _mock_review(self, ledger: dict[str, Any]) -> dict[str, Any]:
        return {
            "project_id": str(ledger.get("project_id") or PROJECT_ID),
            "chapter_id": str(ledger.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "status": "passed",
            "score": 100,
            "issues": [],
        }

    def _adjudicate(
        self,
        chapter: str,
        ledger: dict[str, Any],
        issues: list[dict[str, Any]],
    ) -> dict[str, Any]:
        prompt = "\n".join(
            [
                "Adjudicate every issue index. Return exactly one decision per index.",
                "--- PROPOSED ISSUES ---",
                json.dumps(
                    [{"issue_index": index, **item} for index, item in enumerate(issues)],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                "--- FULL PROPOSED LEDGER ---",
                json.dumps(ledger, ensure_ascii=False, separators=(",", ":")),
                "--- SOURCE CHAPTER ---",
                chapter,
            ]
        )
        return self.call_llm_json_with_schema(
            self.prompt_text("source_event_ledger_issue_adjudicator_prompt.md"),
            prompt,
            "platform_script_issue_adjudication.schema.json",
        )

    def _normalize_review(
        self,
        raw: dict[str, Any],
        chapter: str,
        ledger: dict[str, Any],
    ) -> dict[str, Any]:
        ledger_text = json.dumps(ledger, ensure_ascii=False)
        issues: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        for issue in raw.get("issues", []):
            if not isinstance(issue, dict):
                continue
            source_evidence = str(issue.get("source_evidence") or "").strip()
            ledger_evidence = str(issue.get("ledger_evidence") or "").strip()
            issue_type = str(issue.get("issue_type") or "")
            if not source_evidence or source_evidence not in chapter:
                continue
            if issue_type != "missing_event" and (not ledger_evidence or ledger_evidence not in ledger_text):
                continue
            key = (issue_type, source_evidence, str(issue.get("problem") or ""))
            if key in seen:
                continue
            seen.add(key)
            issues.append(
                {
                    "issue_type": issue_type,
                    "severity": str(issue.get("severity") or "medium"),
                    "source_evidence": source_evidence[:300],
                    "ledger_evidence": ledger_evidence[:300],
                    "problem": str(issue.get("problem") or "Ledger issue."),
                    "required_change": str(issue.get("required_change") or "Correct the ledger."),
                }
            )
        penalty = sum(24 if item["severity"] == "high" else 10 if item["severity"] == "medium" else 4 for item in issues)
        score = max(0, 100 - penalty)
        status = "failed" if any(item["severity"] == "high" for item in issues) else "passed"
        return {
            "project_id": str(ledger.get("project_id") or PROJECT_ID),
            "chapter_id": str(ledger.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "status": status,
            "score": score,
            "issues": issues,
        }

    def _local_transfer_issues(self, chapter: str, ledger: dict[str, Any]) -> list[dict[str, Any]]:
        ledger_text = json.dumps(ledger, ensure_ascii=False)
        issues: list[dict[str, Any]] = []
        return_verbs = ["递还", "归还", "交还", "还给"]
        for paragraph in [item.strip() for item in chapter.splitlines() if item.strip()]:
            verb = next((item for item in return_verbs if item in paragraph), "")
            if not verb:
                continue
            object_name = ""
            before = paragraph.split(verb, 1)[0]
            if "把" in before:
                object_name = before.rsplit("把", 1)[-1].strip("，。！？；：、 ")[-16:]
            represented = any(item in ledger_text for item in return_verbs)
            if represented and (not object_name or object_name in ledger_text):
                continue
            issues.append(
                {
                    "issue_type": "missing_event",
                    "severity": "high",
                    "source_evidence": paragraph[:300],
                    "ledger_evidence": "",
                    "problem": f"The ledger omits an explicit return handoff ({verb}) for {object_name or 'an object'}.",
                    "required_change": "Add an atomic event preserving the returning actor, object, recipient, and post-handoff owner.",
                }
            )
        return issues

    def _local_causal_trigger_issues(self, chapter: str, ledger: dict[str, Any]) -> list[dict[str, Any]]:
        ledger_text = json.dumps(ledger, ensure_ascii=False)
        source_markers = ["刻意", "故意", "佯装", "诈人", "引开注意", "转移注意"]
        ledger_markers = ["刻意", "故意", "佯装", "诈", "误导", "引开", "转移", "分散", "诱使"]
        if any(marker in ledger_text for marker in ledger_markers):
            return []
        paragraphs = [item.strip() for item in chapter.splitlines() if item.strip()]
        for index, paragraph in enumerate(paragraphs):
            if not any(marker in paragraph for marker in source_markers):
                continue
            start = max(0, index - 2)
            evidence = "\n\n".join(paragraphs[start : index + 1])
            return [
                {
                    "issue_type": "missing_event",
                    "severity": "high",
                    "source_evidence": evidence[-300:],
                    "ledger_evidence": "",
                    "problem": "The ledger omits an explicit tactical feint that causes another character to look away before the acquisition action.",
                    "required_change": "Add an atomic causal event for the spoken/visible feint, its target, and the attention shift it produces before the next action.",
                }
            ]
        return []

    def _rescore(self, review: dict[str, Any]) -> dict[str, Any]:
        issues = [item for item in review.get("issues", []) if isinstance(item, dict)]
        penalty = sum(
            24 if item.get("severity") == "high" else 10 if item.get("severity") == "medium" else 4
            for item in issues
        )
        review["score"] = max(0, 100 - penalty)
        review["status"] = "failed" if any(item.get("severity") == "high" for item in issues) else "passed"
        return review
