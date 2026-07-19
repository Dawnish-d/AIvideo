"""Rule-based quality checks for one static video shot."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoAgentError, VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import utc_now


PENALTIES = {"high": 25, "medium": 10, "low": 5}
WARNING_PENALTIES = {"high": 8, "medium": 5, "low": 3}


class ShotQualityReviewerAgent(VideoBaseAgent):
    agent_name = "ShotQualityReviewerAgent"
    stage_id = "shot_quality_review"
    input_files = [
        "video_mvp/shot_table.json",
        "video_mvp/asset_registry.json",
        "video_mvp/composition_plan.json",
        "video_mvp/shot_render_manifest.json",
    ]
    output_files = ["video_mvp/shot_quality_report.json"]

    def run(self, shot_id: str, *, profile: str = "structural") -> dict[str, Any]:
        if profile not in {"structural", "release"}:
            raise VideoAgentError("Review profile must be structural or release.")
        shot_table = self.read_video_json("shot_table.json")
        registry = self.read_video_json("asset_registry.json")
        shots = shot_table.get("shots")
        assets = registry.get("assets")
        if not isinstance(shots, list) or not isinstance(assets, list):
            raise VideoAgentError("shot_table.json and asset_registry.json must contain arrays.")
        shot = next((item for item in shots if isinstance(item, dict) and item.get("shot_id") == shot_id), None)
        records = {str(item.get("asset_id")): item for item in assets if isinstance(item, dict) and item.get("asset_id")}
        composition = self._read_scoped_optional(Path("composition_plans") / f"{shot_id}.json", "composition_plan.json")
        render = self._read_scoped_optional(Path("rendered_shots") / f"{shot_id}_manifest.json", "shot_render_manifest.json")
        checks: list[dict[str, Any]] = []
        checks.append(self._check("shot_exists", shot is not None, "high", "Shot exists." if shot else f"Shot {shot_id} does not exist."))

        composition_matches = bool(composition and composition.get("shot_id") == shot_id)
        checks.append(
            self._check(
                "composition_plan_exists",
                composition_matches,
                "high",
                "Composition plan exists for this shot." if composition_matches else "Composition plan is missing for this shot.",
            )
        )
        layers = composition.get("layers") if composition_matches else None
        checks.append(self._composition_layer_check(layers))
        if profile == "release" and composition_matches and composition.get("layout") == "full_frame":
            checks.append(
                self._check(
                    "shot_required_assets_ready",
                    bool(layers),
                    "high",
                    "Full-frame story artwork replaces separate registry layers for release rendering."
                    if layers
                    else "Full-frame story artwork is missing.",
                )
            )
        else:
            checks.append(self._required_assets_check(shot, records))

        preview = self.video_dir / "shot_previews" / f"{shot_id}_preview.png"
        checks.append(self._check("preview_exists", preview.is_file(), "high", "Preview image exists." if preview.is_file() else "Preview image is missing."))

        render_matches = bool(render and render.get("shot_id") == shot_id)
        checks.append(
            self._check(
                "render_manifest_exists",
                render_matches,
                "high",
                "Render manifest exists for this shot." if render_matches else "Render manifest is missing for this shot.",
            )
        )
        render_status = str(render.get("status") or "") if render_matches else ""
        checks.append(
            self._check(
                "render_status",
                render_status == "rendered",
                "high",
                "Render manifest status is rendered." if render_status == "rendered" else f"Render status is {render_status or 'missing'}.",
            )
        )
        output = self.video_dir / "rendered_shots" / f"{shot_id}.mp4"
        checks.append(self._check("rendered_video_exists", output.is_file(), "high", "Rendered MP4 exists." if output.is_file() else "Rendered MP4 is missing."))

        subtitle = composition.get("subtitle") if composition_matches else None
        subtitle_text = subtitle.get("text") if isinstance(subtitle, dict) else ""
        checks.append(
            self._check(
                "subtitle_exists",
                bool(str(subtitle_text or "").strip()),
                "low",
                "Subtitle/dialogue is present." if str(subtitle_text or "").strip() else "Subtitle/dialogue is empty.",
            )
        )
        if profile == "release":
            checks.extend(
                self._release_checks(
                    shot_id,
                    composition if composition_matches else {},
                    render if render_matches else {},
                    layers,
                    records,
                )
            )
        score = self._score(checks)
        has_warning = any(item["status"] == "warning" for item in checks)
        has_failed_render = render_matches and render_status == "failed"
        status = "failed" if has_failed_render or score < 60 else "warning" if has_warning or score < 85 else "passed"
        report = {
            "project_id": str(registry.get("project_id") or PROJECT_ID),
            "shot_id": shot_id,
            "profile": profile,
            "status": status,
            "score": score,
            "checks": checks,
            "recommendations": self._recommendations(checks, render),
            "created_at": utc_now(),
        }
        self.write_video_json(Path("shot_quality_reports") / f"{shot_id}.json", report)
        self.write_video_json("shot_quality_report.json", report)
        return report

    def _release_checks(
        self,
        shot_id: str,
        composition: dict[str, Any],
        render: dict[str, Any],
        layers: Any,
        records: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        layout = str(composition.get("layout") or "")
        layout_check = self._check(
            "release_layout",
            layout != "storyboard" and bool(layout),
            "high",
            "Composition uses a story-facing layout." if layout and layout != "storyboard" else "Storyboard cards are review artifacts, not release-ready story footage.",
        )

        mock_assets: list[str] = []
        if isinstance(layers, list):
            for layer in layers:
                asset_id = str(layer.get("asset_id") or "") if isinstance(layer, dict) else ""
                record = records.get(asset_id)
                if record and str(record.get("generation_backend") or "").lower() == "mock":
                    mock_assets.append(asset_id)
        mock_check = self._check(
            "release_visual_assets",
            not mock_assets and bool(layers),
            "high",
            "No mock visual assets are used." if not mock_assets and layers else f"Mock visual assets are still present: {', '.join(mock_assets) or 'unknown'}.",
        )

        audio = render.get("audio") if isinstance(render, dict) else None
        audio_included = isinstance(audio, dict) and audio.get("status") == "included"
        audio_check = self._check(
            "release_audio",
            audio_included,
            "medium",
            "Narration audio is included in the rendered MP4." if audio_included else "Rendered MP4 has no narration audio.",
        )
        semantic_check = self._semantic_review_check(shot_id, composition)
        return [layout_check, mock_check, audio_check, semantic_check]

    def _semantic_review_check(self, shot_id: str, composition: dict[str, Any]) -> dict[str, Any]:
        path = self.video_dir / "semantic_reviews" / f"{shot_id}.json"
        review: dict[str, Any] = {}
        if path.is_file():
            data = self.read_video_json(Path("semantic_reviews") / f"{shot_id}.json")
            if isinstance(data, dict):
                review = data
        source_path = ""
        layers = composition.get("layers")
        if isinstance(layers, list) and layers and isinstance(layers[0], dict):
            source_path = str(layers[0].get("source_path") or "")
        approved = (
            review.get("status") == "approved"
            and review.get("shot_id") == shot_id
            and (not source_path or review.get("source_path") == source_path)
        )
        return self._check(
            "release_semantic_review",
            approved,
            "high",
            "Representative frames have an approved semantic visual review."
            if approved
            else "Release requires an approved semantic review matching the current shot artwork.",
        )

    def _read_optional(self, filename: str) -> dict[str, Any]:
        path = self.video_path(filename)
        if not path.is_file():
            return {}
        data = self.read_video_json(filename)
        return data if isinstance(data, dict) else {}

    def _read_scoped_optional(self, scoped: Path, legacy: str) -> dict[str, Any]:
        if self.video_path(scoped).is_file():
            data = self.read_video_json(scoped)
            return data if isinstance(data, dict) else {}
        return self._read_optional(legacy)

    def _composition_layer_check(self, layers: Any) -> dict[str, Any]:
        if not isinstance(layers, list) or not layers:
            return self._check("composition_layer_files_exist", False, "high", "Composition plan has no image layers.")
        missing = []
        for layer in layers:
            source_path = str(layer.get("source_path") or "") if isinstance(layer, dict) else ""
            target = Path(source_path)
            if not target.is_absolute():
                target = self.project_dir / target
            if not source_path or not target.is_file():
                missing.append(source_path or "unknown layer source")
        if missing:
            return self._check("composition_layer_files_exist", False, "high", f"Composition layer files are missing: {', '.join(missing)}.")
        return self._check("composition_layer_files_exist", True, "high", "All composition layer files exist.")

    def _required_assets_check(self, shot: dict[str, Any] | None, records: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if not shot:
            return self._check("shot_required_assets_ready", False, "high", "Shot is missing, so required assets cannot be checked.")
        issues: list[tuple[str, str, str]] = []
        for asset_id in shot.get("required_assets", []):
            asset_id = str(asset_id)
            record = records.get(asset_id)
            asset_type = str(record.get("asset_type") if record else self._asset_type(asset_id))
            if asset_type == "audio" and record and record.get("status") == "skipped":
                continue
            if self._asset_ready(record):
                continue
            severity = {"scene": "high", "character": "high", "prop": "medium", "audio": "low"}.get(asset_type, "medium")
            issues.append((asset_id, asset_type, severity))
        if not issues:
            return self._check("shot_required_assets_ready", True, "high", "All required visual assets are ready; audio is optional.")
        highest = self._highest_severity([item[2] for item in issues])
        details = ", ".join(f"{asset_id} ({asset_type})" for asset_id, asset_type, _ in issues)
        return self._check(
            "shot_required_assets_ready",
            False,
            highest,
            f"Some required assets are not ready: {details}.",
            status="warning",
        )

    def _asset_ready(self, record: dict[str, Any] | None) -> bool:
        if not record or record.get("status") != "generated":
            return False
        value = str(record.get("file_path") or "")
        path = Path(value)
        if not path.is_absolute():
            path = self.project_dir / path
        return path.is_file()

    def _asset_type(self, asset_id: str) -> str:
        for asset_type in ("scene", "character", "prop", "audio"):
            if asset_id.startswith(f"{asset_type}_"):
                return asset_type
        return "prop"

    def _highest_severity(self, values: list[str]) -> str:
        for severity in ("high", "medium", "low"):
            if severity in values:
                return severity
        return "low"

    def _check(
        self,
        name: str,
        passed: bool,
        severity: str,
        message: str,
        *,
        status: str | None = None,
    ) -> dict[str, str]:
        return {"name": name, "status": status or ("passed" if passed else "failed"), "severity": severity, "message": message}

    def _score(self, checks: list[dict[str, Any]]) -> int:
        penalty = 0
        for check in checks:
            severity = str(check["severity"])
            if check["status"] == "failed":
                penalty += PENALTIES[severity]
            elif check["status"] == "warning":
                penalty += WARNING_PENALTIES[severity]
        return max(0, 100 - penalty)

    def _recommendations(self, checks: list[dict[str, Any]], render: dict[str, Any]) -> list[str]:
        recommendations: list[str] = []
        for check in checks:
            if check["status"] == "passed":
                continue
            name = check["name"]
            if name == "composition_plan_exists":
                recommendations.append("Compose the static preview before rendering.")
            elif name == "composition_layer_files_exist":
                recommendations.append("Regenerate missing image assets, then compose the shot again.")
            elif name == "shot_required_assets_ready":
                recommendations.append("Generate the missing required image assets for this shot.")
            elif name == "preview_exists":
                recommendations.append("Compose the static preview before rendering.")
            elif name == "render_status" and "ffmpeg" in str(render.get("error") or "").lower():
                recommendations.append("Install FFmpeg or set FFMPEG_BINARY.")
            elif name in {"render_manifest_exists", "render_status", "rendered_video_exists"}:
                recommendations.append("Render the preview with FFmpeg before final review.")
            elif name == "release_layout":
                recommendations.append("Use a story-facing composite or full-frame image instead of the storyboard review layout.")
            elif name == "release_visual_assets":
                recommendations.append("Replace mock placeholders with real generated or supplied story artwork.")
            elif name == "release_audio":
                recommendations.append("Generate narration and rerender the shot with an audio track.")
            elif name == "release_semantic_review":
                recommendations.append("Inspect representative frames and save an approved semantic review for the current artwork.")
            else:
                recommendations.append(check["message"])
        return list(dict.fromkeys(recommendations))
