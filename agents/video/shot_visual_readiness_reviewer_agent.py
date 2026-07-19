from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now


class ShotVisualReadinessReviewerAgent(VideoBaseAgent):
    agent_name = "ShotVisualReadinessReviewerAgent"
    stage_id = "shot_visual_readiness"
    input_files = ["video_mvp/shot_table.json", "video_mvp/shot_frame_prompts.json", "video_mvp/shot_frame_registry.json"]
    output_files = ["video_mvp/shot_visual_readiness_review.json"]

    def run(self) -> dict[str, Any]:
        table = self.read_video_json("shot_table.json")
        registry = self.read_video_json("shot_frame_registry.json")
        shots = [item for item in table.get("shots", []) if isinstance(item, dict)]
        records = [item for item in registry.get("frames", []) if isinstance(item, dict)]
        record_by_shot = {str(item.get("shot_id")): item for item in records if item.get("shot_id")}
        issues: list[dict[str, str]] = []
        ready_ids: list[str] = []
        unique_ready_ids: list[str] = []
        for shot in shots:
            shot_id = str(shot.get("shot_id") or "")
            record = record_by_shot.get(shot_id)
            if not shot.get("requires_unique_frame"):
                if shot.get("source_frame_id"):
                    ready_ids.append(str(shot.get("source_frame_id")))
                continue
            if not record or record.get("status") not in {"generated", "approved"}:
                issues.append({"shot_id": shot_id, "severity": "high", "issue_type": "missing_unique_frame", "message": "A state-changing beat has no generated frame bound to its current source events."})
                continue
            expected_events = [str(item) for item in shot.get("source_event_ids", [])]
            if [str(item) for item in record.get("source_event_ids", [])] != expected_events:
                issues.append({"shot_id": shot_id, "severity": "high", "issue_type": "stale_event_binding", "message": "The frame was generated for a different source-event contract."})
                continue
            source_frame_id = str(record.get("source_frame_id") or "")
            frame_path = self.video_dir / "shot_frames" / f"{source_frame_id}.png"
            if not source_frame_id or not frame_path.is_file():
                issues.append({"shot_id": shot_id, "severity": "high", "issue_type": "missing_frame_file", "message": "The registry record exists but its PNG file is missing."})
                continue
            ready_ids.append(source_frame_id)
            unique_ready_ids.append(source_frame_id)
        duplicates = {frame_id for frame_id, count in Counter(unique_ready_ids).items() if count > 1}
        for frame_id in sorted(duplicates):
            issues.append({"shot_id": frame_id, "severity": "high", "issue_type": "shared_state_change_frame", "message": "One frame is reused for multiple shots that require distinct visual state changes."})
        unique_ready = len(set(ready_ids))
        score = max(0, 100 - 18 * sum(item["severity"] == "high" for item in issues) - 7 * sum(item["severity"] == "medium" for item in issues))
        review = {
            "project_id": str(table.get("project_id") or PROJECT_ID),
            "chapter_id": str(table.get("chapter_id") or "chapter_001"),
            "created_at": utc_now(),
            "status": "failed" if any(item["severity"] == "high" for item in issues) else "passed",
            "score": score,
            "metrics": {
                "shot_count": len(shots),
                "required_unique_frame_count": sum(bool(item.get("requires_unique_frame")) for item in shots),
                "ready_frame_count": len(ready_ids),
                "distinct_ready_frame_count": unique_ready,
                "visual_diversity_ratio": round(unique_ready / len(shots), 3) if shots else 0,
            },
            "issues": issues,
        }
        self.write_video_json("shot_visual_readiness_review.json", review)
        return review
