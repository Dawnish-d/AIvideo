---
task_id: web-video-mvp-page
status: done
topic: Web 视频化 MVP 独立页面集成
updated: 2026-07-15 01:49 +08:00
---

# Task: Web 视频化 MVP 独立页面集成

## Goal

在现有本地 Web 控制台中新增独立视频化页面，主页只提供跳转入口；视频页可运行 Video MVP、查看工程产物，并用前端 Mock 播放器检查分镜节奏。

## Current State

- 已完成并验证。
- 首页侧边栏提供“视频化 MVP”入口，跳转到独立 `/video?token=...` 页面。
- 视频页提供 Video MVP 状态、运行控制、镜头列表、工程产物查看、任务输出和 Mock 分镜播放器。
- 视频页后端 API 已接入 `/api/video/state`、`/api/video/artifact`、`/api/video/preview`、`/api/video/run`。
- 当前项目后续又演进到更完整的单镜头视频阶段；本任务只记录本对话完成的 Web 视频页集成，不覆盖 `single-shot-video-pipeline` 的真实内容阻塞。

## Decisions

- 不把视频化工程面板塞进主页；主页只保留跳转入口。
- `Mock 视频化` 不要求 API Key。
- `LLM 规划视频化` 在启动前检查 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`，但素材生成仍保持 Mock/占位路径。
- 视频产物读取使用固定白名单，避免任意路径读取。
- Mock 播放器只在前端根据 JSON 预览分镜，不导出真实视频文件。

## Files and Areas

- `tools/web_console.py`: 新增视频页面、视频 API、视频运行命令构造、视频产物/preview 安全读取，并在主页增加入口。
- `tests/test_web_console.py`: 新增视频页面、视频 API、白名单读取、运行入口和页面安全测试。

## Validation

- 本对话完成时验证：
  - `python -m pytest tests/test_web_console.py -q` -> `33 passed`
  - `python -m pytest tests/test_web_console.py tests/test_video_mvp_workflow.py -q` -> `37 passed`
  - `python -m pytest -q` -> `64 passed`
- 知识回填时当前仓库验证：
  - `python -m pytest -q` -> `90 passed in 74.11s`

## Blockers

- None for this Web integration task.

## Next Step

- No remaining implementation step for this task.
- Future visual correctness work belongs to `.codex/tasks/single-shot-video-pipeline.md`.
