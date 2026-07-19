---
task_id: comfyui-asset-generation
status: done
topic: Mock and minimal ComfyUI image asset generation
updated: 2026-07-15 01:47 +08:00
---

# Task: Mock and minimal ComfyUI image asset generation

## Goal

Add a Windows-compatible asset-generation layer that reads `video_mvp/visual_prompts.json`, generates character/scene/prop files with either a deterministic mock backend or a minimal ComfyUI txt2img backend, and updates `video_mvp/asset_registry.json` without requiring ComfyUI for normal mock development.

## Current State

- `AssetImageGeneratorAgent` supports `mock` and `comfyui`, creates type-specific directories under `video_mvp/generated_assets/`, and records generation metadata per asset.
- Mock mode creates labeled PNG files with Pillow and falls back to JSON placeholder files when Pillow is unavailable.
- The ComfyUI client performs a structured health check, loads an API-format workflow, submits `/prompt`, polls `/history/{prompt_id}`, and downloads output through `/view`.
- `workflows/comfyui/basic_txt2img.json` is the only supported real workflow. ControlNet, LoRA, image-to-image, image-to-video, and video generation are outside this task.
- Image failures are recorded as `failed` without aborting the registry update; unsupported assets such as audio are recorded as `skipped`.

## Decisions

- Keep `mock` as the default image backend so local development and tests do not depend on ComfyUI.
- Select the backend with CLI `--backend` when provided, otherwise with `IMAGE_BACKEND`; `COMFYUI_ENABLED` remains a compatibility/reserved setting.
- Use standard-library HTTP support in the ComfyUI client and keep the real integration limited to one repository-owned txt2img workflow.
- Report unreachable ComfyUI instances clearly and direct the user to `python main.py --check-comfyui`.
- Do not store API keys or require any external image service credentials.

## Files and Areas

- `.env.example`: ComfyUI URL, workflow directory, backend, model, and image-format examples.
- `config.py`: image-backend and ComfyUI environment settings.
- `main.py`: `--generate-assets`, `--backend`, `--mock`, and `--check-comfyui` routing.
- `agents/video/asset_image_generator_agent.py` and `agents/video/__init__.py`: asset selection, generation, status updates, and exports.
- `tools/comfyui_client.py`: mock generation, health checks, and minimal ComfyUI workflow execution.
- `workflows/comfyui/basic_txt2img.json`: API-format SDXL txt2img example workflow.
- `schemas/asset_registry.schema.json`: generated/failed/skipped registry states and generation metadata.
- `docs/setup_comfyui.md`: Windows setup, configuration, backend differences, and troubleshooting.
- `tests/test_asset_image_generator.py`: mock, repeat-run, unavailable-server, and fake-ComfyUI protocol coverage.

## Validation

- At task completion, `python -m pytest -q` reported `68 passed`; later repository work increased the current suite to 90 passing tests.
- A real-project mock run completed with 25 selected assets: 20 generated, 5 skipped, and 0 failed.
- The minimal ComfyUI success path was exercised with a fake local HTTP server, including prompt submission, history polling, and image download.
- With no live ComfyUI at `http://127.0.0.1:8188`, `python main.py --check-comfyui` returned a structured connection error instead of crashing.
- `python main.py --validate-only` remained valid after asset-generation changes.

## Blockers

- None for the mock backend or the minimal adapter implementation.
- Live inference against the user's ComfyUI installation was not verified because no service was running. The repository workflow currently names `sd_xl_base_1.0.safetensors`; the installed checkpoint name must match or the workflow must be adjusted.

## Next Step

Continue through [.codex/tasks/single-shot-video-pipeline.md](single-shot-video-pipeline.md): start or connect ComfyUI, verify the local checkpoint name, generate real assets for `shot_001`, and visually inspect the composed result.
