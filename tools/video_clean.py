"""Delete only temporary artifacts created by the static-shot stage."""

from __future__ import annotations

import shutil
from pathlib import Path


TEMPORARY_DIRECTORIES = ("generated_assets", "shot_previews", "rendered_shots")
TEMPORARY_FILES = ("composition_plan.json", "shot_render_manifest.json", "shot_quality_report.json")
LEGACY_VIDEO_FILES = ("shot_plan.json", "missing_assets.json", "shot_review.json", "final_video_plan.json")


def clean_video_temporary_files(project_dir: str | Path, include_legacy_video: bool = False) -> list[Path]:
    """Remove generated video outputs without touching source video-MVP data."""
    video_dir = Path(project_dir) / "video_mvp"
    removed: list[Path] = []
    for name in TEMPORARY_DIRECTORIES:
        target = video_dir / name
        if target.is_dir():
            shutil.rmtree(target)
            removed.append(target)
    for name in TEMPORARY_FILES:
        target = video_dir / name
        if target.is_file():
            target.unlink()
            removed.append(target)
    if include_legacy_video:
        legacy_targets = [video_dir / name for name in LEGACY_VIDEO_FILES]
        legacy_targets.extend(video_dir.glob("composition_*.json"))
        legacy_targets.extend(video_dir.glob("*legacy*"))
        for target in dict.fromkeys(legacy_targets):
            if target.is_dir():
                shutil.rmtree(target)
                removed.append(target)
            elif target.is_file():
                target.unlink()
                removed.append(target)
    return removed
