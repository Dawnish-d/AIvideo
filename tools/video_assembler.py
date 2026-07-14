from __future__ import annotations

from pathlib import Path
from typing import Any

from config import PROJECT_ID
from storage.file_store import read_json, utc_now, write_json


class VideoAssembler:
    def __init__(self, project_dir: str | Path, video_dir: str | Path | None = None) -> None:
        self.project_dir = Path(project_dir)
        self.video_dir = Path(video_dir) if video_dir is not None else self.project_dir / "video_mvp"

    def assemble(self) -> dict[str, Any]:
        composition_plan = read_json(self.video_dir / "composition_plan.json")
        shot_review = read_json(self.video_dir / "shot_review.json")
        shots = composition_plan.get("shots", [])
        total_duration = sum(int(shot.get("duration_sec", 0)) for shot in shots)
        review_status = shot_review.get("overall_status", "fail")
        status = "ready_for_render" if review_status in {"pass", "pass_with_warnings"} else "needs_revision"
        final_plan = {
            "project_id": composition_plan.get("project_id", PROJECT_ID),
            "chapter_id": composition_plan.get("chapter_id", "chapter_001"),
            "title": f"{composition_plan.get('chapter_id', 'chapter_001')}_video_mvp",
            "created_at": utc_now(),
            "total_duration_sec": total_duration,
            "shots": [shot.get("shot_id") for shot in shots],
            "status": status,
            "review_status": review_status,
            "render_mode": "mock_plan_only",
            "next_steps": [
                "Connect real image generation backend through ComfyUIClient.",
                "Connect MoviePy or FFmpeg renderer for composition_plan.json.",
                "Add visual review model after rendered previews exist.",
            ],
        }
        write_json(self.video_dir / "final_video_plan.json", final_plan)
        return final_plan

