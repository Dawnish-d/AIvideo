# Project Progress

## Current Status

- Summary: Continuous final-video optimization is active. The current baseline is a standalone, source-grounded 16-shot, 52.12-second vertical final. It passes deterministic review 100, source-semantic review 100, cold-audience comprehension 97, and visual readiness 100 with 16 distinct frames. The next quality frontier is selected true subject motion and stronger mastered audio.
- Last updated: 2026-07-19 16:20 +08:00

## Active Tasks

| Task ID | Status | Topic | Task file | Last updated |
| --- | --- | --- | --- | --- |
| `video-quality-optimization-loop` | `in_progress` | Continuously improve and inspect final video quality | [.codex/tasks/video-quality-optimization-loop.md](.codex/tasks/video-quality-optimization-loop.md) | 2026-07-19 16:20 +08:00 |

## Key Decisions

- Project-scoped stable knowledge belongs in `AGENTS.md`; volatile shared status belongs here; substantial task details belong under `.codex/tasks/`.
- The project root is the independent Git repository `ai_novel_system/`, not its parent workspace.
- `python main.py --video-mvp --mock` is the deterministic Video MVP data-layer command only; real/mocked image assets, composition, render, and review are separate downstream commands.
- The local Web console keeps Video MVP controls on a separate `/video` page; the homepage should only link to it rather than embedding video panels.
- Video Web artifact and preview reads must use fixed allowlists and validated `shot_id` values.
- A mock/storyboard MP4 is a structural pipeline artifact. It must not be reported as semantically correct story footage, even when the current rule-based report scores 100.
- ComfyUI remains an optional external service and is not installed automatically into `.workspace_deps/`.
- Asset generation defaults to `mock`; CLI `--backend` overrides `IMAGE_BACKEND`, while `COMFYUI_ENABLED` remains reserved/compatible configuration. Per-asset failures are persisted in the registry instead of aborting the whole generation run.
- Current code, tests, root `README.md`, and current operating docs take precedence over historical Word files under `docs/reference/`.
- The CLI release review must reject storyboard cards, mock visual assets, and missing narration; structural review remains available for deterministic regression checks.
- Edge TTS is the primary narration backend. Windows System.Speech is only a fallback because the current local Chinese SAPI voice is registered but produces invalid audio.
- API credentials are used only at runtime and are never copied into tracked source, task records, or progress files.
- Multi-shot evidence is shot-scoped under `composition_plans/`, `rendered_shots/*_manifest.json`, `semantic_reviews/`, and `shot_quality_reports/`; legacy single files are compatibility aliases for the latest shot.
- Platform video scripts must preserve an atomic source-event spine and an audible intent -> tactic -> consequence path; more than two consecutive silent causal beats or six seconds without a bridge fails content review.
- State-changing frames are accepted only through exact shot/source-event registry bindings; stale same-name images do not count as ready.
- The release path uses hard cuts for the current action short and content signatures for shot-level resume. Changed script, source frame, crop, sound, or motion invalidates only the affected shot.
- Each short must carry one episode promise and one concrete payoff. Later rules, lore, and anomalies move to later episodes; the current ending may retain at most one unresolved major question.
- Content acceptance includes a source-blind cold-audience review that must identify protagonist, setting, goal, stakes, obstacle, tactic, outcome, and the remaining question without access to the novel.
- Approved frames can migrate after beat reordering by identical source-event tuple. A repeated tuple still needs a distinct frame for each state-changing use.

## Open Tasks

- Add a true image-to-video or equivalent motion backend for selected hero shots while keeping the 52.12-second current final as a comparison baseline.
- Replace or supplement procedural foley with a mastered/licensed sound pack or pluggable audio provider.
- Add release-level semantic scoring against actual rendered frames, not only manifests and manually inspected contact sheets.
- Refresh `docs/AI小说IP自动孵化系统_当前功能总览.docx`; its 9-page 2026-07-10 content still reports 68 tests and says FFmpeg/video composition is not implemented.

## Blockers

- Release output is available, but the current `video_mvp_manifest.json` is stale and still records an earlier failed orchestration. The final content path mixed direct agent calls, manual story-scope correction, built-in image generation, and deterministic release rendering, so it is not yet a clean one-command provenance record.
- Provider/model/request metadata is not written to LLM logs; only agent, stage, prompt, response, parse status, and redacted errors are persisted.
- ComfyUI remains offline and the supplied VoltAPI key does not expose image generation, but built-in image generation remains an active path for still frames.

## Activity Log

### 2026-07-19 16:20 +08:00 — 同步项目更新到 GitHub

- Request: Synchronize the accumulated local project updates to GitHub.
- Outcome: Reviewed the independent repository and remote branch, excluded ignored runtime outputs and credentials, validated the complete accumulated change set, and synchronized it to `origin/main`.
- Files changed: All current source, prompts, schemas, tests, operating docs, and project knowledge records; ignored runtime outputs remained local.
- Validation: `git fetch --prune origin` succeeded with no divergence; credential scan found no token-like values; `git diff --check` found no whitespace errors; full pytest suite passed with `116 passed in 72.06s`; project validation returned `valid: true`.
- Next steps: Continue the active video-quality optimization loop from the synchronized `main` baseline.

### 2026-07-19 13:46 +08:00 — API与智能体运行审计

- Request: Verify whether the supplied API key was actually called, identify every AI used in the process, and determine whether the previously designed agents operated normally.
- Outcome: Confirmed real VoltAPI `gpt-5.4` calls through the runtime key for script/review work; separated text LLM, built-in image generation, Edge neural TTS, and deterministic rendering; classified current, historical/legacy, and bypassed agents. Found that the final release manifest is complete but the Video MVP orchestration manifest is stale, so the final was a hybrid iterative run rather than one clean end-to-end agent run.
- Files changed: Project knowledge records only.
- Validation: LLM logs contain 108 raw-response records and 107 prompt records; current reviews pass at 100/100/97; release manifest shows 16 compositions, 14 generated voices plus 2 silent skips, 16 sound mixes, and 16 rendered shots.
- Next steps: Add provider/model/request metadata to redacted logs, unify direct-agent execution with the manifest, mark legacy agents explicitly, and run a clean provenance-complete Video MVP workflow.

### 2026-07-19 13:29 +08:00 — 单集闭环与冷观众成片重构

- Request: Correct the direction after recognizing that a viewer who had not read the novel could not understand the final video as a complete story.
- Outcome: Rewrote the episode around one standalone arc—otherworld harbor, resource stakes, Qin Xiao obstacle, tactical misdirection, knife/rope acquisition, accidental chart reveal, escape, and temporary cooperation with Su Lan. Removed registration requirements and the sea/chart anomaly; added a source-blind cold-audience reviewer; added exact-event frame migration; generated two missing setup frames; rerendered and visually inspected the new final; replaced unsupported checkmark glyphs.
- Files changed: Platform planner/reviewer prompts and workflow; `ColdAudienceReviewerAgent` and schema; exact-event frame rebinding in `platform_shot_frame_prompt_builder_agent.py`; current project script/shot/frame review artifacts; two new project-bound key frames; tests; README and project knowledge files.
- Validation: Deterministic review 100; semantic review 100; cold-audience review 97; visual readiness 100 with 16/16 distinct frames; final MP4 52.122 seconds at 1080x1920/25 fps H.264/AAC; `final_video_contact_v7.png` inspected; targeted suite 50 passed; full suite 116 passed; project validation valid.
- Next steps: Add true image-to-video motion to selected hero shots, improve sound/music mastering, and score the rendered video itself while preserving this release as the baseline.

### 2026-07-19 07:17 +08:00 — 重构故事因果与17镜头成片

- Request: Improve whether the content is reasonable, correct, aesthetically valuable, and capable of actually telling the story at Bilibili/Douyin quality.
- Outcome: Rebuilt the story as an atomic event ledger and reviewed 17-beat platform script; added causal-audio gating and repair, source-event frame bindings, a new tactical hook frame, compact subtitle styling, speaker-specific TTS, procedural foley, varied authored camera motion, and a resumable one-command release pipeline. Produced and visually inspected the new 17-shot final.
- Files changed: Video ledger/script/reviewer/frame/readiness agents and schemas/prompts; `shot_static_composer_agent.py`; `platform_shot_table_builder_agent.py`; `voiceover_generator.py`; `shot_sound_designer.py`; `release_video_pipeline.py`; `main.py`; tests and project knowledge files; ignored runtime frames/audio/renders under `projects/novel_001/video_mvp/`.
- Validation: Deterministic content review 100; semantic review passed; visual readiness 100 with 17/17 ready and diversity 1.0; final MP4 45.921 seconds at 1080x1920/25 fps; full suite 113 passed, final targeted suite 40 passed, project validation valid; all 17 midpoint frames inspected in `final_video_contact_v5.png`; resume verified for all 17 and then partial invalidation after motion changes.
- Next steps: Animate selected hero shots with true subject motion, improve sound-library quality, and automate semantic review of actual rendered frames while preserving this final as the baseline.

### 2026-07-19 00:40 +08:00 — 第四镜头通行资格对峙

- Request: Continue optimizing the complete video.
- Outcome: Integrated the three-character registration scene, shortened its narration after the first render, rerendered it from 9.20 to 8.40 seconds, and approved the final representative frames.
- Files changed: Ignored runtime shot 004 frame/audio/video/evidence plus project progress records.
- Validation: Shot 004 is H.264 1080x1920 25 fps with mono 48 kHz AAC, 8.40 seconds; start/middle/end frames passed character identity, token, team stance, antagonist direction, subtitle, and crop checks.
- Next steps: Generate and review the final storm-light shot 005, then assemble all five shots.

### 2026-07-19 00:32 +08:00 — 第三镜头海图合作

- Request: Continue optimizing the complete video.
- Outcome: Integrated the consistent Lin Zhou/Su Lan chart scene, generated concise narration, rendered shot 003, inspected representative frames, and approved its semantic review.
- Files changed: Ignored runtime shot 003 frame/audio/video/evidence plus project progress records.
- Validation: Shot 003 is H.264 1080x1920 25 fps with mono 48 kHz AAC, 8.44 seconds; release review passed at 100; start/middle/end frames passed identity, hand, focal-point, subtitle, and crop checks.
- Next steps: Generate and review the three-character confrontation/cooperation composition for shot 004.

### 2026-07-19 00:20 +08:00 — 第二镜头与逐镜头证据修复

- Request: Continue improving the actual final video.
- Outcome: Integrated and rendered `shot_002`, visually approved its start/middle/end frames, and brought its release score to 100. Fixed multi-shot evidence overwrites by persisting composition, render, semantic review, and quality artifacts per shot while retaining latest-result compatibility files.
- Files changed: `agents/video/shot_static_composer_agent.py`, `agents/video/shot_quality_reviewer_agent.py`, `tools/shot_renderer.py`, `tests/test_video_next_stage.py`, project knowledge files; ignored runtime shot 002 assets and per-shot evidence.
- Validation: Targeted video/sequence tests `28 passed`; shots 001 and 002 independently pass release review at 100; shot 002 ffprobe reports H.264 1080x1920 25 fps, mono 48 kHz AAC, 7.08 seconds; contact sheet visually inspected.
- Next steps: Generate and review shot 003 with Lin Zhou/Su Lan identity continuity.

### 2026-07-19 00:10 +08:00 — 首个真实镜头与多镜头装配

- Request: Continue optimizing from actual final-video quality without stopping.
- Outcome: Copied the generated harbor artwork into the project, added a reusable `full_frame` composition layout, shortened narration to 38 Chinese characters, regenerated voice, and rendered `shot_001`. Added a multi-shot assembler with synchronized video/audio crossfades.
- Files changed: `agents/video/shot_static_composer_agent.py`, `main.py`, `tools/video_sequence_assembler.py`, `tests/test_video_next_stage.py`, `tests/test_video_sequence_assembler.py`, project knowledge files; ignored runtime frame/audio/video/report artifacts.
- Validation: Full-frame and sequence targeted tests `26 passed`; `shot_001` ffprobe reports H.264 1080x1920 25 fps, mono 48 kHz AAC, 7.64 seconds; release review passed at 100; start/middle/end contact sheet visually inspected with stable centered motion and correct story content.
- Next steps: Generate consistent artwork for `shot_002`, then repeat through `shot_005` and assemble the final sequence.

### 2026-07-18 23:55 +08:00 — 持续优化AI视频成片效果

- Request: Continuously optimize the whole project using the supplied VoltAPI service, judge progress from the final rendered video, and do not stop without user permission.
- Outcome: Verified VoltAPI text connectivity; added Edge TTS shot narration, narration-aware FFmpeg mixing/duration, and a release review profile. Generated a Chinese narration sample, rerendered `shot_001` with an audio stream, and correctly downgraded the remaining mock/storyboard artifact from structural 100 to release 50.
- Files changed: `main.py`, `requirements.txt`, `tools/voiceover_generator.py`, `tools/shot_renderer.py`, `agents/video/shot_quality_reviewer_agent.py`, `tests/test_video_next_stage.py`, `AGENTS.md`, `PROJECT_PROGRESS.md`, `.codex/tasks/video-quality-optimization-loop.md`, `.codex/tasks/single-shot-video-pipeline.md`; ignored runtime audio/video/report artifacts under `projects/novel_001/video_mvp/`.
- Validation: VoltAPI model listing and `gpt-5.4-mini` Responses API call succeeded; targeted tests `23 passed`; full suite `94 passed`; ffprobe found H.264 1080x1920 25 fps plus mono AAC, duration 13.72 seconds; release review failed at 50 for the expected visual reasons while narration passed.
- Next steps: Generate a real full-frame `shot_001` image, rerender and inspect frames, then expand to a multi-shot sequence.

### 2026-07-15 01:51 +08:00 — ComfyUI 与项目文档知识回填

- Request: Backfill this conversation's asset-generation preparation, minimal real ComfyUI txt2img integration, README/Word consolidation, file organization, validation, blockers, and next steps into the shared knowledge system.
- Outcome: Added two completed task records, promoted only code-verified backend/status/checkpoint and documentation-authority rules into `AGENTS.md`, and preserved the newer 90-test single-shot status plus the concurrently added Video MVP data-layer and Web-page histories.
- Files changed: `AGENTS.md`, `PROJECT_PROGRESS.md`, `.codex/tasks/comfyui-asset-generation.md`, `.codex/tasks/project-documentation-refresh.md`.
- Validation: Current implementation was cross-checked in `config.py`, `main.py`, `agents/video/asset_image_generator_agent.py`, `tools/comfyui_client.py`, and `workflows/comfyui/basic_txt2img.json`. Historical task evidence records 68 passing tests, successful mock generation/validation, fake-ComfyUI protocol coverage, and a clear offline connection error; no runtime code changed in this backfill turn.
- Next steps: Keep `single-shot-video-pipeline` blocked until ComfyUI or another real image source is available; then verify the local checkpoint, generate real assets, perform semantic frame review, and refresh the stale 9-page Word overview against the current 90-test feature set.

### 2026-07-15 01:49 +08:00 — Web 视频化 MVP 独立页面

- Request: Backfill this conversation's work after implementing a separate Web page for the Video MVP and opening the local Web console.
- Outcome: Recorded the completed Web Video MVP integration. The homepage links to `/video`, and the video page exposes run controls, status summaries, artifact viewing, preview JSON access, and a Mock storyboard player through local-token-protected APIs.
- Files changed: `tools/web_console.py`, `tests/test_web_console.py`, `.codex/tasks/web-video-mvp-page.md`, `PROJECT_PROGRESS.md`, `AGENTS.md`.
- Validation: During implementation, `tests/test_web_console.py` passed with 33 tests, `tests/test_web_console.py tests/test_video_mvp_workflow.py` passed with 37 tests, and then-current full pytest passed with 64 tests. During knowledge backfill, current full pytest passed with `90 passed in 74.11s`.
- Next steps: No remaining Web Video MVP page work. Real visual-content work remains tracked in `.codex/tasks/single-shot-video-pipeline.md`.

### 2026-07-15 01:47 +08:00 — 视频 MVP 数据层回填

- Request: Backfill shared knowledge from the conversation that added the lightweight Video MVP data layer.
- Outcome: Recorded the completed data-layer task, clarified that `--video-mvp --mock` only generates deterministic JSON data, and preserved newer single-shot pipeline status as the active blocked task.
- Files changed: `AGENTS.md`, `PROJECT_PROGRESS.md`, `.codex/tasks/video-mvp-data-layer.md`.
- Validation: Prior implementation turn ran `python main.py --video-mvp --mock`, `python main.py --validate-only`, targeted video/schema/Web tests, and `python -m pytest -q` with 63 passing tests.
- Next steps: No remaining action for the data-layer task; continue the separate `single-shot-video-pipeline` task when real image generation is available.

### 2026-07-15 01:36 — 初始化项目跨对话知识

- Request: Scan the repository and initialize project-level stable instructions, shared progress, task-record rules, and the substantial-task handoff.
- Outcome: Created the three-layer knowledge system, recorded the existing single-shot real-content blocker, and reviewed all 9 pages of the current-function Word overview. The Word content was identified as stale and was not allowed to override current code/test facts.
- Files changed: `AGENTS.md`, `PROJECT_PROGRESS.md`, `.codex/tasks/README.md`, `.codex/tasks/single-shot-video-pipeline.md`.
- Validation: `90 passed in 59.16s`; `python main.py --validate-only` returned `valid: true`; ComfyUI connection check failed explicitly at `127.0.0.1:8188`; the current-function DOCX rendered to 9 PNG pages and every page was inspected.
- Next steps: Keep these files merged and current on future turns; resume the blocked single-shot task when real image generation is available.

### 2026-07-10 22:24 — 单镜头视频内容复核

- Request: Inspect the rendered MP4 because its content was reported incorrect.
- Outcome: Frame inspection confirmed a top-left-anchored zoom bug and that the visible content was a mock storyboard rather than story footage. The zoom was changed to a centered 4% push-in; the semantic-content issue remains blocked on real assets.
- Files changed: `tools/shot_renderer.py`, `tests/test_video_next_stage.py`; regenerated ignored runtime artifacts under `projects/novel_001/video_mvp/`.
- Validation: Full pytest suite passed with 90 tests; ffprobe reported H.264, 1080x1920, 25 fps, and 5 seconds; frames at 0, 1, 2.5, and 4.8 seconds were inspected.
- Next steps: Generate real assets and perform semantic visual review; do not treat the structural quality score as content approval.
