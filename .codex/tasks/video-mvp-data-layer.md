---
task_id: video-mvp-data-layer
status: done
topic: Lightweight Video MVP data layer
updated: 2026-07-15 01:47 +08:00
---

# Task: Lightweight Video MVP data layer

## Goal

Convert existing `adaptation_scene.json` and `asset_requirements.json` into a lightweight Video MVP data layer without calling real image generation, video generation, voiceover, editing, ComfyUI, FFmpeg, MoviePy, or Jianying tools.

## Current State

- Done. `python main.py --video-mvp --mock` reads existing `projects/novel_001` upstream files and does not regenerate the novel.
- The command generates:
  - `projects/novel_001/video_mvp/shot_table.json`
  - `projects/novel_001/video_mvp/asset_registry.json`
  - `projects/novel_001/video_mvp/visual_prompts.json`
  - `projects/novel_001/video_mvp/video_mvp_manifest.json`
- Missing upstream files produce a clear error naming `chapters/chapter_001/adaptation_scene.json` and `adaptation/asset_requirements.json`.

## Decisions

- Keep the data-layer stage deterministic and local; no LLM, image, audio, video, or editing API is called by `--video-mvp`.
- Use three builder stages: `ShotTableBuilderAgent`, `AssetRegistryBuilderAgent`, and `VisualPromptBuilderAgent`.
- First-version asset registry entries use `status: pending` and empty `file_path`.
- `visual_prompts.json` groups prompts as `character_prompts`, `scene_prompts`, and `prop_prompts`, each with Chinese and English prompt fields.
- Legacy heavier video planning modules may remain in source, but the supported `--video-mvp` path uses the lightweight data layer.

## Files and Areas

- `main.py`: routes `--video-mvp` and `--video-only` before novel generation.
- `workflows/novel_to_video_mvp.py`: orchestrates the three data-layer stages, manifest updates, logs, and schema validation.
- `agents/video/shot_table_builder_agent.py`: builds `shot_table.json`.
- `agents/video/asset_registry_builder_agent.py`: builds `asset_registry.json`.
- `agents/video/visual_prompt_builder_agent.py`: builds `visual_prompts.json`.
- `agents/video/__init__.py`: exports the three builder agents.
- `schemas/shot_table.schema.json`, `schemas/asset_registry.schema.json`, `schemas/visual_prompts.schema.json`, `schemas/video_mvp_manifest.schema.json`: validate the four data-layer outputs.
- `config.py` and `tools/validate_project.py`: include the new Video MVP required files and schema map.
- `tools/web_console.py`: reads and displays the new data-layer artifacts.
- `tests/test_video_mvp_workflow.py`, `tests/test_schema_validation.py`, and `tests/test_web_console.py`: cover the new command, schemas, and Web state.

## Validation

- `python main.py --video-mvp --mock` completed and generated all four target JSON files.
- `python main.py --validate-only` returned `valid: true`.
- `python -m pytest tests\test_video_mvp_workflow.py tests\test_schema_validation.py -q` -> `10 passed`.
- `python -m pytest tests\test_web_console.py -q` -> `33 passed`.
- `python -m pytest -q` -> `63 passed` in the data-layer implementation turn.

## Blockers

- None for the lightweight data layer.

## Next Step

No further action is required for this task. Downstream real-asset and single-shot semantic-video work is tracked separately in `.codex/tasks/single-shot-video-pipeline.md`.
