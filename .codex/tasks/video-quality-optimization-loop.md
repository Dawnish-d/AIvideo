---
task_id: video-quality-optimization-loop
status: in_progress
topic: Continuous final-video quality optimization
updated: 2026-07-19 16:20 +08:00
---

# Task: Continuous final-video quality optimization

## Goal

Continuously improve the project by generating actual video artifacts, inspecting their visible and audible result, and iterating until the user explicitly allows the work to stop.

## Current State

- The current release is a 16-shot, 52.12-second, 1080x1920 vertical short at `projects/novel_001/video_mvp/final/final_video.mp4`.
- The episode scope is intentionally narrow and standalone: Lin Zhou wakes in an otherworld harbor, learns the goal and stakes, cannot overpower Qin Xiao, uses misdirection, obtains a knife and rope, accidentally reveals a chart, escapes, and forms a temporary partnership with chart-reading Su Lan.
- Registration requirements, the sea light, and the glowing chart pattern were removed from this episode. The ending pays off the acquired resources and temporary partnership before leaving only one question: whether they can leave the initial harbor.
- Deterministic review passes at 100, independent source-semantic review passes at 100, and the source-blind cold-audience review passes at 97. A cold viewer correctly identified protagonist, setting, goal, stakes, obstacle, tactic, outcome, and the single unresolved question.
- Visual readiness passes at 100: 16/16 unique frames are ready, all 16 are distinct, and visual diversity is 1.0. Two new frames cover the non-spoiling rope-cut cold open and the scarce-resource harbor setup.
- Approved frames can now migrate after beat reordering by exact source-event tuple. Repeated event tuples reserve the existing frame for the later chronological beat so a cold-open repeat still requires a distinct image.
- The final contact sheet `video_mvp/debug/final_video_contact_v7.png` was inspected after replacing unsupported checkmark glyphs with readable Chinese labels.
- Audio remains speaker-specific Edge TTS with harbor ambience and event-specific procedural foley. The release path resumed unchanged shots and rerendered only subtitle-affected shots on the final pass.
- VoltAPI text connectivity remains available through `https://voltapi.ai/v1` and `gpt-5.4`; credentials remain runtime-only.
- Runtime audit confirms that the supplied VoltAPI key was used through `OPENAI_API_KEY` for real `gpt-5.4` Chat Completions during planner and review work. Logs contain successful parsed responses but intentionally do not persist the key.
- The final release pipeline is complete (`release_render_manifest.json`: 16/16 rendered), but `video_mvp_manifest.json` is stale and still reports an earlier failed orchestration because the final content agents were run directly and the script was manually narrowed after the planner violated scope. This release is therefore hybrid, not evidence of one clean end-to-end agent-orchestrator run.
- The accumulated source, tests, prompts, schemas, operating docs, and task records were prepared for a clean `main` branch synchronization to `origin/main`; runtime outputs and credentials remain excluded.

## Decisions

- Final-video quality, representative-frame inspection, and audible playback properties are the acceptance evidence; structural manifests alone are insufficient.
- Keep API credentials runtime-only even though the user authorized their use.
- Use Edge TTS as the primary narration backend and Windows System.Speech only as an offline fallback.
- Use built-in image generation for the current real visual sample because the supplied VoltAPI channel does not expose image generation.
- Judge the content path as intent -> tactic -> consequence. Silence is emphasis, not a substitute for storytelling.
- One short carries one episode promise and one concrete payoff. Later rules, lore, and anomalies move to a later episode instead of competing with the current payoff.
- A release script must pass a source-blind cold-audience test that can answer who, where, goal, stakes, obstacle, tactic, outcome, and one unresolved question.
- A source-grounded visual does not excuse an unsupported claim introduced by audio, subtitle, ownership, or handoff direction.
- State-changing frames are valid only when the registry matches the current shot and exact source-event IDs.
- Prefer hard cuts for the current action short; use transitions only when they serve an explicit temporal or emotional change.

## Files and Areas

- `agents/video/source_event_ledger_agent.py` and reviewer: atomic source truth and continuity audit.
- `agents/video/platform_script_*`: platform planning, deterministic review, semantic review, causal-audio repair, and issue adjudication.
- `agents/video/platform_shot_frame_prompt_builder_agent.py` and `shot_visual_readiness_reviewer_agent.py`: frame prompt hashes, source-event bindings, and visual release gate.
- `agents/video/shot_static_composer_agent.py`: full-frame composition, authored crop, and compact subtitle treatment.
- `tools/voiceover_generator.py`: shot-scoped Edge TTS/Windows narration generation and manifests.
- `tools/shot_sound_designer.py`: procedural ambience and event-specific foley mixes.
- `tools/shot_renderer.py`: mixed-audio-aware FFmpeg export, dynamic duration, AAC, and loudness normalization.
- `tools/video_sequence_assembler.py`: ordered multi-shot assembly and final MP4 manifest.
- `tools/release_video_pipeline.py`: one-command fail-closed render, content signatures, and shot-level resume.
- `projects/novel_001/video_mvp/`: ignored runtime sample artifacts and final baseline.

## Validation

- Full repository suite: `116 passed in 55.72s` with UTF-8 subprocess mode.
- Targeted video/workflow/schema suite: `50 passed in 24.08s`.
- `python main.py --validate-only`: valid, with no missing files, schema errors, JSON errors, or manifest errors.
- Content gates: deterministic 100, source-semantic 100, cold-audience 97 with one low pacing note and one open loop.
- Visual readiness: passed 100 with 16/16 distinct ready frames and diversity ratio 1.0.
- Final MP4 ffprobe: 52.122 seconds, 20,232,094 bytes, approximately 3.11 Mbps; H.264/AAC at 1080x1920 and 25 fps.
- Final midpoint contact sheet `video_mvp/debug/final_video_contact_v7.png` was visually inspected for story order, non-spoiling hook, resource goal, action causality, chart payoff, temporary partnership, subtitle readability, and removal of later-episode material.
- Pre-sync repository verification on 2026-07-19: full suite `116 passed in 72.06s`; `python main.py --validate-only` returned `valid: true`; `git diff --check` reported no whitespace errors; credential scan found no token-like values.

## Blockers

- The release artifact itself is not blocked. The main audit gap is incomplete orchestration accounting: provider/model metadata is not persisted and the Video MVP manifest does not reflect the direct-agent/manual finalization path.

## Next Step

First make orchestration evidence truthful: persist provider/model/request metadata without secrets, record direct agent executions, and produce one clean completed Video MVP manifest. Then continue true image-to-video motion, audio mastering, and rendered-media semantic scoring while preserving the 52.12-second release baseline.
