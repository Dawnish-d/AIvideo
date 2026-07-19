# Project Instructions

## Project Overview

- This repository is a Windows-oriented Python MVP for generating the first chapter of an AI-assisted novel and preparing a minimal novel-to-video pipeline.
- The supported novel flow uses seven ordered agents: story bible, character, outline, chapter draft, review, one revision, and adaptation extraction.
- The supported video flow is content-first: it builds and reviews an atomic source-event ledger, plans and independently reviews a platform script, binds every state-changing shot to a verified frame, then composes, voices, sound-designs, renders, and assembles a vertical release sequence.
- The default project ID is `novel_001`. Paths can be redirected with `AI_NOVEL_INPUT_PATH`, `AI_NOVEL_PROJECTS_DIR`, and `AI_NOVEL_PROJECT_DIR` where supported.
- The repository is an MVP, not a complete video-production system.

## Repository Structure

- `main.py`: command-line entry point for novel generation, validation, diagnostics, the local Web console, Video MVP, asset generation, shot composition, rendering, and review.
- `config.py`: paths, stage IDs, environment-backed settings, supported API modes, and image backends.
- `llm_client.py`: OpenAI/compatible API integration, JSON extraction/repair, mock responses, and error redaction.
- `agents/`: seven novel agents plus video data, asset, composition, and review agents.
- `workflows/`: first-chapter and Video MVP orchestration; `workflows/comfyui/` contains the minimal txt2img workflow.
- `tools/`: validation, diagnostics, export, cleanup, Web console, ComfyUI client, static-shot renderer, and legacy video assembly helpers.
- `storage/`: JSON, Markdown, JSONL, manifest, and environment-file helpers.
- `prompts/`: LLM prompts used by novel and video planning stages.
- `schemas/`: JSON Schemas for structured outputs.
- `tests/`: pytest coverage for storage, LLM modes, schemas, workflows, image generation, shot rendering/review, and the Web console.
- `input/project_input.json`: default user-guided novel input.
- `projects/`: generated runtime output; intentionally ignored by Git.
- `docs/`: current operating docs and historical reference material. Current behavior is governed by code, tests, root `README.md`, and current docs rather than historical files under `docs/reference/`.
- `.workspace_deps/`: ignored workspace-local Python environment and FFmpeg binaries.

## Setup and Development Commands

Create an isolated workspace environment:

```powershell
python -m venv .workspace_deps/venv
& .\.workspace_deps\venv\Scripts\python.exe -m pip install --upgrade pip
& .\.workspace_deps\venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.workspace_deps\venv\Scripts\python.exe -m pip install Pillow
```

`requirements.txt` currently declares `openai`, `python-dotenv`, `pydantic`, `jsonschema`, `pytest`, and `edge-tts`. Pillow is optional for the application but required to produce PNG mock assets and static shot previews.

Use the workspace FFmpeg without changing the system PATH:

```powershell
$env:FFMPEG_BINARY="$PWD\.workspace_deps\ffmpeg\bin\ffmpeg.exe"
```

Common commands:

```powershell
python main.py --mock
python main.py --video-mvp --mock
python main.py --generate-assets --mock --shot-id shot_001
python main.py --check-comfyui
python main.py --generate-assets --backend comfyui --shot-id shot_001
python main.py --compose-shot --shot-id shot_001 --layout storyboard
python main.py --compose-shot --shot-id shot_001 --layout composite
python main.py --compose-shot --shot-id shot_001 --layout full_frame
python main.py --generate-voiceover --shot-id shot_001 --voice-backend edge_tts --voice-rate 2
python main.py --render-shot --shot-id shot_001 --motion slow_zoom_in
python main.py --review-shot --shot-id shot_001 --review-profile release
python main.py --assemble-video --transition fade --transition-duration 0.35
python main.py --render-video-release --voice-backend edge_tts --transition none
python main.py --web
```

ComfyUI is an optional external service. Check it with `python main.py --check-comfyui`; do not assume it is installed or running.

## Build, Test, and Validation

- Run the full suite with `python -m pytest -q`, preferably through `.workspace_deps/venv`.
- Validate the generated default project with `python main.py --validate-only`.
- Generate a diagnostic report with `python main.py --diagnose`.
- Use `python main.py --help` as the authoritative CLI surface.
- Tests must not require a live OpenAI service, live ComfyUI service, or system FFmpeg; external integrations are mocked where appropriate.
- When video output changes, verify both machine properties (manifest/ffprobe) and representative frames. Structural quality checks alone do not establish semantic correctness.

## Architecture and Data Flow

Novel generation:

```text
input/project_input.json
-> StoryBibleBuilderAgent
-> CharacterBuilderAgent
-> OutlinePlannerAgent
-> ChapterWriterAgent
-> ReviewerAgent
-> ReviserAgent
-> AdaptationExtractorAgent
-> projects/novel_001/
```

Agents share `BaseAgent`, which checks required inputs, builds prompts, calls `llm_client`, validates structured output, retries once after a schema error, records diagnostics, and saves outputs.

Content-first Video MVP:

```text
final.md + adaptation_scene.json
-> SourceEventLedgerAgent
-> SourceEventLedgerReviewerAgent
-> PlatformScriptPlannerAgent
-> PlatformScriptReviewerAgent + PlatformScriptSemanticReviewerAgent
-> PlatformShotTableBuilderAgent
-> PlatformShotFramePromptBuilderAgent
-> ShotVisualReadinessReviewerAgent
-> AssetRegistryBuilderAgent
-> VisualPromptBuilderAgent
-> verified shot frames
-> ShotStaticComposerAgent (full_frame)
-> Edge TTS + procedural ambience/foley
-> tools/shot_renderer.py (FFmpeg)
-> tools/video_sequence_assembler.py
-> video_mvp/final/final_video.mp4
```

- The supported image backends are `mock` and `comfyui`.
- Asset generation handles character, scene, and prop images; unsupported types such as audio are marked `skipped`. Individual generation errors are recorded as `failed` in `asset_registry.json` without aborting the whole registry update.
- Backend selection uses CLI `--backend` when supplied and otherwise `IMAGE_BACKEND`; `COMFYUI_ENABLED` is currently a compatibility/reserved setting rather than the active backend selector.
- `python main.py --video-mvp --mock` covers only the deterministic data-layer stages and writes `shot_table.json`, `asset_registry.json`, `visual_prompts.json`, and `video_mvp_manifest.json`; image generation, shot composition, MP4 rendering, and rule-based review are separate downstream commands.
- The ComfyUI client supports the repository's minimal txt2img workflow and records generation metadata per asset.
- Edge TTS is the primary shot narration backend; Windows System.Speech is available as an offline fallback.
- The renderer consumes `video_mvp/shot_previews/<shot_id>_preview.png`, automatically includes `video_mvp/generated_audio/<shot_id>.wav` when present, extends duration to fit narration, normalizes loudness, and writes a 25 fps, 1080x1920 H.264/AAC MP4.
- Shot review supports `structural` and `release` profiles. The CLI defaults to `release`, which rejects storyboard review layouts, mock image assets, and missing narration.
- `full_frame` composition consumes `video_mvp/shot_frames/<shot_id>.png` for release-oriented story artwork and adds the shot subtitle without relying on mock registry layers.
- The sequence assembler consumes ordered `video_mvp/rendered_shots/<shot_id>.mp4` files, applies optional synchronized `xfade`/`acrossfade` transitions, and writes `video_mvp/final/final_video.mp4` plus `final_video_manifest.json`.
- `python main.py --render-video-release` is the fail-closed one-command release path. It requires a passed visual-readiness review, writes `release_render_manifest.json`, and resumes only shot artifacts whose content/source-frame signature still matches.
- Platform content review rejects missing source-event links, merged decisive actions, unsupported completion, speaker/type errors, and causal action montages that remain silent for more than two beats or six seconds.
- Each short should carry one episode promise and one concrete payoff. The source-blind `ColdAudienceReviewerAgent` must be able to identify protagonist, setting, goal, stakes, obstacle, tactic, outcome, and at most one unresolved major question without reading the novel.
- State-changing shots are reusable only when `shot_frame_registry.json` matches the current exact `source_event_ids`, approved status, and existing frame file. After beat reordering, approved frames may migrate to a new positional `shot_id` by identical source-event tuple; repeated tuples still require distinct frames.
- Shot audio combines speaker-specific Edge TTS with restrained procedural harbor ambience and event-specific foley; the renderer prefers the mixed WAV and normalizes the final AAC track.
- Multi-shot evidence is stored per shot in `video_mvp/composition_plans/<shot_id>.json`, `rendered_shots/<shot_id>_manifest.json`, `semantic_reviews/<shot_id>.json`, and `shot_quality_reports/<shot_id>.json`. The legacy singular files remain latest-result compatibility aliases.
- `tools/web_console.py` uses Python's standard-library HTTP server and is restricted to local hosts.
- The Web console homepage is for first-chapter controls and navigation. Video MVP controls live on the separate `/video` page and use `/api/video/state`, `/api/video/artifact`, `/api/video/preview`, and `/api/video/run`.
- Web artifact readers use explicit allowlists; video preview reads validate `shot_id` and only serve files from `video_mvp/shot_previews/`.
- Some legacy/detailed modules (`ShotPlannerAgent`, `AssetSelectorAgent`, `AssetGeneratorAgent`, `ShotComposerAgent`, `ShotReviewerAgent`, and `VideoAssembler`) remain in source but are not part of the supported `main.py` command path.

## Coding Conventions

- Follow the existing Python style: `from __future__ import annotations`, `pathlib.Path`, type hints, small explicit helpers, and JSON-serializable dictionaries at module boundaries.
- Read and write project text as UTF-8. Preserve Chinese content with `ensure_ascii=False` in JSON intended for people.
- Keep structured outputs aligned with the schemas in `schemas/` and add or update pytest coverage when behavior changes.
- Prefer dependency injection for external command/network calls so tests remain offline and deterministic.
- Keep generated output under `projects/`, local dependencies under `.workspace_deps/`, and temporary archives/renders outside tracked source paths.
- Never commit or document real API keys, tokens, passwords, or unredacted external-service errors containing credentials.
- Unknown: the repository currently has no dedicated formatter, linter, or static-type-checker configuration. Follow the existing source style unless one is added explicitly.

## Task Workflow

- At the start of project work, read this file, `PROJECT_PROGRESS.md`, and the linked `.codex/tasks/<task-id>.md` for any continuing substantial task.
- Store stable operating knowledge here, volatile shared state in `PROJECT_PROGRESS.md`, and detailed multi-turn handoff notes in `.codex/tasks/`.
- Use only these task statuses: `planned`, `in_progress`, `blocked`, `done`, and `superseded`.
- Update the detailed task file before its summary in `PROJECT_PROGRESS.md`; merge concurrent edits rather than replacing them.
- Keep one canonical home for each fact set and link to it elsewhere instead of duplicating independently editable descriptions.

## Definition of Done

- The requested behavior is implemented without breaking the supported CLI paths.
- Relevant targeted tests and the full pytest suite pass.
- Generated project data passes `--validate-only` when the change affects the main novel output.
- External-service failures are explicit and leave useful manifests/logs rather than silently succeeding.
- Video changes receive frame-level visual inspection in addition to structural checks.
- Mock assets and storyboard review cards are clearly identified as test artifacts, not accepted as semantically correct story footage.
- README/docs and the cross-conversation knowledge files are updated when commands, architecture, constraints, or current task state changes.
- No secrets or unrelated generated artifacts are added to Git.

## Known Constraints and Pitfalls

- Only the first chapter and one review/revision pass are supported.
- ComfyUI support is minimal txt2img only; there is no ControlNet, LoRA, image-to-image, image-to-video, or character-consistency training.
- The example ComfyUI workflow expects a checkpoint named `sd_xl_base_1.0.safetensors`; verify or edit that filename to match the local ComfyUI model installation before real generation.
- There is no licensed BGM library, generative image-to-video motion, database, multi-user authentication, public deployment, or automatic publishing. Current motion is limited to subtle FFmpeg push/pull/pan, and current ambience/foley is procedural rather than a mastered sound-effects library.
- The local Web console must not be exposed to a LAN or the public internet.
- Mock image assets are labeled placeholders. A successful mock render proves the file/encoding path, not story-image correctness.
- The rule-based shot quality report checks file and manifest structure; its numeric score is not a semantic visual-quality score.
- Storyboard layout is an asset-review card. Use real generated assets and the layout appropriate to the intended review before treating an MP4 as story content.
- `slow_zoom_in` must remain centered; unanchored FFmpeg `zoompan` crops content toward the top-left.
- `docs/AI小说IP自动孵化系统_当前功能总览.docx` currently predates the single-shot FFmpeg stage and still reports 68 tests. Until it is refreshed, use current code, tests, root `README.md`, and `docs/video_next_stage.md` as the authority for implemented behavior.

## Project Knowledge Files

- `PROJECT_PROGRESS.md`: current cross-conversation status, open work, decisions, blockers, and activity log.
- `.codex/tasks/README.md`: task-record rules and template.
- `.codex/tasks/web-video-mvp-page.md`: completed handoff for the separate Web Video MVP page integration.
- `.codex/tasks/single-shot-video-pipeline.md`: detailed handoff for the current real-content single-shot issue.
- `.codex/tasks/video-mvp-data-layer.md`: completed lightweight Video MVP data-layer history.
- `.codex/tasks/comfyui-asset-generation.md`: completed mock and minimal ComfyUI asset-generation history.
- `.codex/tasks/project-documentation-refresh.md`: completed README/Word organization history and the reason the Word overview now needs another refresh.
- `README.md`: public project overview and command reference.
- `docs/video_next_stage.md`: current single-shot video workflow.
- `docs/setup_comfyui.md`: ComfyUI setup and troubleshooting.
