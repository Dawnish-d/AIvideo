from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now


class ShotReviewerAgent(VideoBaseAgent):
    agent_name = "ShotReviewerAgent"
    stage_id = "shot_review"
    input_files = [
        "video_mvp/shot_plan.json",
        "video_mvp/composition_plan.json",
        "video_mvp/asset_registry.json",
    ]
    output_files = ["video_mvp/shot_review.json"]

    def run(self) -> dict[str, Any]:
        shot_plan = self.read_video_json("shot_plan.json")
        composition_plan = self.read_video_json("composition_plan.json")
        registry = self.read_video_json("asset_registry.json")
        registry_by_id = {item.get("asset_id"): item for item in registry.get("assets", [])}
        composition_by_id = {item.get("shot_id"): item for item in composition_plan.get("shots", [])}
        reviews = [
            self._review_shot(shot, composition_by_id.get(shot.get("shot_id"), {}), registry_by_id)
            for shot in shot_plan.get("shots", [])
        ]
        overall_status = self._overall_status(reviews)
        review = {
            "project_id": shot_plan.get("project_id", PROJECT_ID),
            "chapter_id": shot_plan.get("chapter_id", "chapter_001"),
            "created_at": utc_now(),
            "overall_status": overall_status,
            "shots": reviews,
        }
        self.write_video_json("shot_review.json", review)
        return review

    def _review_shot(
        self,
        shot: dict[str, Any],
        composed: dict[str, Any],
        registry_by_id: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        issues: list[dict[str, str]] = []
        for asset_id in shot.get("required_assets", []):
            record = registry_by_id.get(asset_id)
            if not record:
                issues.append(self._issue("error", "missing_asset", f"{asset_id} is missing from asset_registry."))
                continue
            if not record.get("file_path"):
                issues.append(self._issue("error", "missing_file_path", f"{asset_id} has no file_path."))
            elif not self._asset_file_exists(record["file_path"]):
                issues.append(self._issue("error", "missing_file", f"{asset_id} file does not exist."))
            if record.get("status") != "generated":
                issues.append(self._issue("error", "asset_not_generated", f"{asset_id} status is {record.get('status')}."))

        layers = composed.get("layers", [])
        if not any(layer.get("type") == "background" for layer in layers):
            issues.append(self._issue("error", "missing_background", "Shot has no background layer."))
        if shot.get("characters") and not any(layer.get("type") == "character" for layer in layers):
            issues.append(self._issue("error", "missing_character_layer", "Shot has characters but no character layer."))
        if not 3 <= int(shot.get("duration_sec", 0)) <= 5:
            issues.append(self._issue("warning", "duration_out_of_range", "Shot duration should be 3 to 5 seconds."))
        if not shot.get("voiceover") and not shot.get("dialogue"):
            issues.append(self._issue("warning", "missing_audio_text", "Shot has no voiceover or dialogue."))

        z_values = [layer.get("z_index") for layer in layers]
        if len(z_values) != len(set(z_values)):
            issues.append(self._issue("warning", "z_index_conflict", "Layer z_index values should be unique per shot."))

        score = max(0, 10 - sum(2 if item["severity"] == "error" else 1 for item in issues))
        status = "fail" if any(item["severity"] == "error" for item in issues) else (
            "pass_with_warnings" if issues else "pass"
        )
        return {
            "shot_id": shot.get("shot_id"),
            "status": status,
            "score": score,
            "issues": issues,
            "revision_suggestions": self._suggestions(issues),
        }

    def _asset_file_exists(self, file_path: str) -> bool:
        target = Path(file_path)
        if not target.is_absolute():
            target = self.project_dir / target
        return target.exists()

    def _issue(self, severity: str, code: str, message: str) -> dict[str, str]:
        return {"severity": severity, "code": code, "message": message}

    def _suggestions(self, issues: list[dict[str, str]]) -> list[str]:
        suggestions = []
        codes = {item["code"] for item in issues}
        if "missing_asset" in codes or "missing_file" in codes:
            suggestions.append("Rerun asset selection and mock asset generation.")
        if "missing_background" in codes:
            suggestions.append("Add a scene_background asset to the shot composition.")
        if "z_index_conflict" in codes:
            suggestions.append("Assign unique z_index values to every layer in the shot.")
        if "missing_audio_text" in codes:
            suggestions.append("Add either voiceover or dialogue before final assembly.")
        return suggestions

    def _overall_status(self, reviews: list[dict[str, Any]]) -> str:
        if any(item["status"] == "fail" for item in reviews):
            return "fail"
        if any(item["status"] == "pass_with_warnings" for item in reviews):
            return "pass_with_warnings"
        return "pass"

