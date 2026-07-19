# AI 小说 IP 自动孵化系统

这是一个在 Windows 本地运行的 Python MVP，用固定阶段的轻量 Agent 工作流完成：

```text
小说设定
-> 故事圣经 -> 人物卡 -> 第一章大纲 -> 草稿 -> 审稿 -> 一次修改 -> 终稿
-> 改编场景 -> 资产需求
-> Video MVP 镜头表 -> 资产登记表 -> 视觉提示词
-> mock 图片或 ComfyUI txt2img 图片资产
```

当前系统已经覆盖“小说第一章生成、事件级改编、冷观众内容审查、逐镜头图片、分角色配音、音效混音、多镜头剪辑和 FFmpeg 成片”闭环。它仍不包含真正的图生视频人物动作或自动发布。

## 当前状态

截至 2026-07-19，本地验证结果：

- 完整测试：`116 passed`
- 当前真实成片：16 镜头、52.12 秒、1080x1920、H.264/AAC
- 内容审查：确定性 100、原著语义 100、陌生观众理解 97
- 视觉就绪：16/16 独立画面，多样性 1.0
- `python main.py --mock`：通过
- `python main.py --video-mvp --mock`：通过
- `python main.py --generate-assets --mock --shot-id shot_001`：通过（5 张图片、1 个 audio skipped）
- `python main.py --compose-shot --shot-id shot_001 --layout storyboard`：通过
- `python main.py --render-shot --shot-id shot_001 --motion slow_zoom_in`：通过（工作区 FFmpeg）
- `python main.py --review-shot --shot-id shot_001`：通过（100 分）
- `python main.py --validate-only`：通过
- `python main.py --check-comfyui`：命令可用；本机 8188 端口当前未启动 ComfyUI，因此返回结构化连接错误
- 当前 `projects/novel_001` 快照：5 个镜头、25 个资产、20 个已生成图片资产、5 个音频资产已跳过、0 个失败

## 已实现功能

### 1. 小说第一章生成闭环

系统按固定顺序运行 7 个 Agent：

1. `StoryBibleBuilderAgent`：生成故事圣经。
2. `CharacterBuilderAgent`：生成主角人物卡。
3. `OutlinePlannerAgent`：生成第一章大纲。
4. `ChapterWriterAgent`：生成第一章草稿。
5. `ReviewerAgent`：输出结构化审稿报告和评分。
6. `ReviserAgent`：根据评分和意见最多修改一次。
7. `AdaptationExtractorAgent`：生成改编场景表和资产需求表。

支持两种模式：

- Mock：不需要 API Key，使用固定数据完整跑通。
- 真实 LLM：支持 OpenAI 官方 API，以及提供 OpenAI 兼容接口的服务。

真实 LLM 返回的 JSON 会进行解析、schema 校验和一次修复重试。失败会记录原始响应、校验错误、阶段状态和诊断报告，不会静默失败。

### 2. 运行控制与故障恢复

- `--stop-after`：在指定阶段成功后停止，便于调试。
- `--resume-from`：从指定 Agent 阶段继续，避免重复调用前序模型。
- `--debug`：保存额外阶段快照。
- `--validate-only`：只校验已有项目文件和运行清单。
- `--diagnose`：只生成诊断报告。
- 生成日志、Prompt 历史、原始响应、schema 校验和错误报告均分文件保存。

### 3. 本地 Web 控制台

Web 控制台基于 Python 标准库 `http.server`，不依赖前端框架。它可以：

- 编辑并保存 `input/project_input.json`。
- 启动 Mock 或真实 LLM 小说任务。
- 选择停止阶段和续跑阶段。
- 查看小说输出、运行清单、日志、错误和诊断报告。
- 打开独立的视频数据页，运行并查看 Video MVP 数据层结果。
- 在本地设置页配置、脱敏显示、临时使用、持久化或清除 OpenAI API Key。
- 取消正在运行的子进程任务。

安全边界：

- 只允许绑定 `127.0.0.1` 或 `localhost`。
- 启动时生成仅保存在内存中的随机访问 token。
- 所有 `/api/*` 请求都校验 token。
- API Key 不会完整显示，也不会作为 artifact 暴露。
- 响应包含基本安全头，请求体限制为 256 KB，动态内容使用安全文本渲染。

### 4. Video MVP 数据层

该流程读取已有的：

```text
projects/novel_001/chapters/chapter_001/adaptation_scene.json
projects/novel_001/adaptation/asset_requirements.json
```

生成：

```text
projects/novel_001/video_mvp/shot_table.json
projects/novel_001/video_mvp/asset_registry.json
projects/novel_001/video_mvp/visual_prompts.json
projects/novel_001/video_mvp/video_mvp_manifest.json
```

当前数据层是确定性的本地流程，不调用图片、音频或视频 API。输出均经过对应 JSON schema 校验，并写入独立的视频运行日志。

### 5. 图片资产生成

系统从 `video_mvp/visual_prompts.json` 和 `asset_registry.json` 生成角色、场景和道具图片，并更新资产状态。

支持后端：

- `mock`：优先用 Pillow 生成带资产编号的 PNG 占位图；没有 Pillow 时写入 JSON 占位文件。
- `comfyui`：读取 `workflows/comfyui/basic_txt2img.json`，提交 txt2img 任务，轮询执行历史并下载结果图片。

资产状态支持：`pending`、`generated`、`failed`、`skipped`。单个资产失败会写入 `error_message`，不会阻止登记表中其他资产继续处理。音频资产当前统一标记为 `skipped`。

ComfyUI 当前仅支持最小 txt2img，不支持 ControlNet、LoRA、图生图或视频生成。详细安装说明见 [docs/setup_comfyui.md](docs/setup_comfyui.md)。单镜头后续操作见 [docs/video_next_stage.md](docs/video_next_stage.md)。

### 6. 单镜头静态预览、导出与质检

`--compose-shot --shot-id shot_001` 默认使用 storyboard 生成 1080x1920 的分镜预览，`--layout full_frame` 用于正式竖屏画面。`--render-shot` 使用 FFmpeg 按镜头表时长和实际配音长度导出 25 fps、H.264/AAC MP4，支持推近、拉远和左右横移；FFmpeg 不存在时会返回清晰错误并保存 failed manifest。`--review-shot` 分别检查实际合成图层、镜头完整资产就绪状态、预览、渲染和字幕。

内容优先的视频链路会先建立原文事件账本，再依次执行事件连续性审核、平台脚本规划、规则审核、独立原著语义审核、完全不读取小说的冷观众理解审核、镜头表生成、逐镜头提示词和视觉就绪审核。每条短片只承载一个本集承诺和一个明确回报，结尾最多保留一个主要问题。`--render-video-release` 只接受视觉就绪审核通过的镜头，并自动完成全镜头合成、分角色 Edge TTS、港口环境声与动作声混音、动态渲染和最终组装。每个镜头使用内容签名断点续跑；脚本、镜头绑定、源图或运动参数改变时只重渲受影响镜头。

支持先用 `--video-clean --include-legacy-video` 清理当前和旧视频临时产物。图片资产生成可用 `--shot-id`、`--asset-id`、`--asset-type`、`--limit` 做小批量筛选，并在登记表写入可复现的 `generation_params`。本地 venv 与 FFmpeg 位于 `.workspace_deps/`；渲染器优先读取 `FFMPEG_BINARY`，再读取 PATH。

## 快速开始

### 1. 获取项目

```powershell
git clone https://github.com/Dawnish-d/AIvideo.git
cd AIvideo
```

### 2. 安装依赖

```powershell
python -m pip install -r requirements.txt
```

Pillow 是 mock PNG 的可选依赖：

```powershell
python -m pip install Pillow
```

不安装 Pillow 也能运行，系统会退化为 JSON 占位文件。

### 3. 生成小说 Mock

```powershell
python main.py --mock
```

### 4. 生成 Video MVP 数据

```powershell
python main.py --video-mvp --mock
$env:FFMPEG_BINARY="$PWD\.workspace_deps\ffmpeg\bin\ffmpeg.exe"
python main.py --render-video-release --voice-backend edge_tts --transition none
```

### 5. 生成 Mock 图片资产

```powershell
python main.py --generate-assets --mock
```

### 6. 启动 Web 控制台

```powershell
python main.py --web
```

程序会打开带随机 token 的本地地址，例如：

```text
http://127.0.0.1:8765/?token=xxxxxxxx
```

## 命令参考

| 命令 | 作用 | 是否需要外部服务 |
| --- | --- | --- |
| `python main.py --setup` | 交互式创建基础输入 | 否 |
| `python main.py --mock` | 运行完整小说 Mock 流程 | 否 |
| `python main.py` | 运行真实 LLM 小说流程 | OpenAI 或兼容 API |
| `python main.py --mock --stop-after reviewer` | Mock 运行并停在审稿阶段 | 否 |
| `python main.py --resume-from reviser` | 从修改阶段继续真实流程 | LLM API |
| `python main.py --validate-only` | 校验已有项目 | 否 |
| `python main.py --diagnose` | 更新诊断报告 | 否 |
| `python main.py --web` | 启动本地 Web 控制台 | 否 |
| `python main.py --video-mvp --mock` | 生成事件账本、平台脚本、审核结果、镜头表、逐镜头提示词与资产登记表 | 否 |
| `python main.py --video-only --mock` | `--video-mvp` 的别名 | 否 |
| `python main.py --generate-assets --mock` | 生成 mock 图片或 JSON 占位资产 | 否 |
| `python main.py --generate-assets --mock --shot-id shot_001` | 仅生成镜头所需图片资产，audio 保持 skipped | 否 |
| `python main.py --video-clean --include-legacy-video` | 清理视频临时产物与旧链路遗留文件 | 否 |
| `python main.py --compose-shot --shot-id shot_001 --layout storyboard` | 生成分镜卡式 1080x1920 静态预览 | Pillow |
| `python main.py --compose-shot --shot-id shot_001 --layout composite` | 生成叠图式 1080x1920 静态预览 | Pillow |
| `python main.py --compose-shot --shot-id shot_001 --layout full_frame` | 生成正式竖屏静态镜头预览 | Pillow |
| `python main.py --generate-voiceover --shot-id shot_001 --voice-backend edge_tts` | 生成镜头级中文神经配音 | Edge TTS、FFmpeg |
| `python main.py --render-shot --shot-id shot_001 --motion slow_zoom_in` | 按镜头/配音时长导出带轻微推近的 H.264/AAC MP4 | FFmpeg |
| `python main.py --review-shot --shot-id shot_001` | 生成规则质检报告 | 否 |
| `python main.py --assemble-video --transition none` | 按镜头表顺序组装已渲染镜头 | FFmpeg |
| `python main.py --render-video-release --voice-backend edge_tts --transition none` | 一键合成、配音、混音、渲染并断点续跑完整竖屏成片 | Pillow、Edge TTS、FFmpeg |
| `python main.py --check-comfyui` | 检查 ComfyUI 地址和端口 | ComfyUI 可选 |
| `python main.py --generate-assets --backend comfyui` | 用 ComfyUI 生成 txt2img 图片 | ComfyUI |
| `python -m pytest -q` | 运行完整测试 | 否 |

## 输入配置

基础小说输入位于：

```text
input/project_input.json
```

至少包含：

```json
{
  "mode": "user_guided",
  "genre": "题材",
  "basic_idea": "核心创意",
  "main_character": "主角设定",
  "style": "写作风格",
  "target_reader": "目标读者",
  "adaptation_priority": true,
  "chapter_count": 1,
  "forbidden_elements": ["不希望出现的内容"]
}
```

真实配置请写入项目根目录 `.env`，不要写入代码、README、测试或日志。参考 `.env.example`：

```text
OPENAI_API_KEY=your_api_key_here
OPENAI_MODEL=gpt-4.1-mini
OPENAI_BASE_URL=
OPENAI_API_MODE=auto

COMFYUI_ENABLED=false
COMFYUI_BASE_URL=http://127.0.0.1:8188
COMFYUI_WORKFLOW_DIR=workflows/comfyui
IMAGE_BACKEND=mock
IMAGE_MODEL=sdxl
IMAGE_OUTPUT_FORMAT=png
```

说明：

- 官方 OpenAI 通常不设置 `OPENAI_BASE_URL`。
- OpenAI 兼容服务通常要求正确的 `/v1` 地址，并常用 `OPENAI_API_MODE=chat_completions`。
- 图片后端优先由命令行 `--backend` 指定，否则读取 `IMAGE_BACKEND`。
- `COMFYUI_ENABLED` 当前作为兼容/预留开关；实际生成后端以 `IMAGE_BACKEND` 或 `--backend` 为准。
- `IMAGE_MODEL` 如果填写具体 `.safetensors`、`.ckpt` 或 `.pt` 文件名，会覆盖 workflow 的 checkpoint 名称。

## 主要输出

### 小说输出

| 内容 | 路径 |
| --- | --- |
| 项目配置 | `projects/novel_001/project_config.json` |
| 运行清单 | `projects/novel_001/run_manifest.json` |
| 故事圣经 | `projects/novel_001/story_bible.json` |
| 人物卡 | `projects/novel_001/characters/character_001.json` |
| 第一章大纲 | `projects/novel_001/outlines/chapter_001_outline.json` |
| 草稿 / 终稿 | `projects/novel_001/chapters/chapter_001/draft_v1.md`、`final.md` |
| 审稿报告 | `projects/novel_001/chapters/chapter_001/review_v1.json` |
| 改编场景 | `projects/novel_001/chapters/chapter_001/adaptation_scene.json` |
| 资产需求 | `projects/novel_001/adaptation/asset_requirements.json` |
| 诊断报告 | `projects/novel_001/debug/diagnostic_report.md` |

### 视频与图片资产输出

| 内容 | 路径 |
| --- | --- |
| 镜头表 | `projects/novel_001/video_mvp/shot_table.json` |
| 原文事件账本与审核 | `projects/novel_001/video_mvp/source_event_ledger.json`、`source_event_ledger_review.json` |
| 平台短视频脚本与审核 | `projects/novel_001/video_mvp/platform_script.json`、`platform_script_review.json`、`platform_script_semantic_review.json` |
| 逐镜头提示与画面绑定 | `projects/novel_001/video_mvp/shot_frame_prompts.json`、`shot_frame_registry.json` |
| 视觉就绪审核 | `projects/novel_001/video_mvp/shot_visual_readiness_review.json` |
| 资产登记表 | `projects/novel_001/video_mvp/asset_registry.json` |
| 视觉提示词 | `projects/novel_001/video_mvp/visual_prompts.json` |
| 视频数据运行清单 | `projects/novel_001/video_mvp/video_mvp_manifest.json` |
| 图片资产 | `projects/novel_001/video_mvp/generated_assets/characters/`、`scenes/`、`props/` |
| 静态合成方案 | `projects/novel_001/video_mvp/composition_plan.json` |
| 静态镜头预览 | `projects/novel_001/video_mvp/shot_previews/shot_001_preview.png` |
| 渲染视频与清单 | `projects/novel_001/video_mvp/rendered_shots/shot_001.mp4`、`shot_render_manifest.json` |
| 镜头混音 | `projects/novel_001/video_mvp/mixed_audio/`、`sound_design_manifests/` |
| 最终成片与发布清单 | `projects/novel_001/video_mvp/final/final_video.mp4`、`final_video_manifest.json`、`release_render_manifest.json` |
| 规则质检报告 | `projects/novel_001/video_mvp/shot_quality_report.json` |
| 视频数据日志 | `projects/novel_001/video_mvp/logs/video_mvp_generation_log.jsonl` |

## 项目目录

```text
ai_novel_system/
|-- agents/                 小说 Agent 与视频数据/资产 Agent
|-- docs/                   安装说明、当前功能总览、历史参考文档
|   |-- reference/          原始需求与历史完成情况 Word
|   `-- setup_comfyui.md    ComfyUI 安装与排错
|-- input/                  用户输入 JSON
|-- projects/               本地生成结果，默认不纳入 Git
|-- prompts/                小说与视频 LLM 提示词
|-- schemas/                所有结构化输出的 JSON schema
|-- storage/                JSON、Markdown、日志和 .env 存储工具
|-- tests/                  pytest 回归测试
|-- tools/                  Web、验证、诊断、导出、渲染和 ComfyUI 客户端
|-- workflows/              小说、Video MVP 与 ComfyUI workflow
|-- .workspace_deps/        本地 venv 与 FFmpeg（忽略，不纳入导出）
|-- config.py               路径、阶段和环境配置
|-- llm_client.py           OpenAI/兼容 API 调用与 JSON 修复
`-- main.py                 命令行入口
```

## 已实现但未接入支持主流程的模块

源码中还保留了 `ShotPlannerAgent`、`AssetSelectorAgent`、`AssetGeneratorAgent`、`ShotComposerAgent`、`ShotReviewerAgent` 和 `VideoAssembler`，以及相应 schema。这些模块可以生成更细的计划或 mock 组合数据，但目前没有统一接入 `main.py` 的受支持命令链，也未纳入当前 68 项回归测试的完整端到端验收。

因此，当前对外可依赖的 Video MVP 功能以以下链路为准：

```text
ShotTableBuilderAgent
-> AssetRegistryBuilderAgent
-> VisualPromptBuilderAgent
-> AssetImageGeneratorAgent
```

## 当前限制

- 只生成第一章，不支持多章连续创作或长篇一致性管理。
- 每轮只进行一次审稿修订，不做无限自动循环。
- ComfyUI 只支持基础 txt2img workflow。
- 不支持 ControlNet、LoRA、图生图、图生视频或角色一致性训练。
- 不生成真实配音、音效、字幕或音乐。
- 仅支持单张静态预览导出为 5 秒 FFmpeg MP4；不支持 MoviePy、多镜头剪辑或图生视频。
- 不执行自动发布。
- 没有数据库、多用户、正式登录、权限系统或公网部署能力。
- Web 控制台只用于本机调试，不应暴露到局域网或公网。

## 测试与排错

```powershell
python -m pytest -q
python main.py --validate-only
python main.py --diagnose
python main.py --check-comfyui
```

常用排错位置：

```text
projects/novel_001/logs/generation_log.jsonl
projects/novel_001/logs/llm_raw_responses.jsonl
projects/novel_001/logs/validation_log.jsonl
projects/novel_001/logs/error_report.md
projects/novel_001/debug/diagnostic_report.md
projects/novel_001/debug/failed_raw_outputs/
projects/novel_001/video_mvp/logs/video_mvp_generation_log.jsonl
```

## 文档

- [ComfyUI 安装与配置](docs/setup_comfyui.md)
- [项目文档索引](docs/README.md)
- `docs/AI小说IP自动孵化系统_当前功能总览.docx`：面向阅读和汇报的完整功能说明
- `docs/reference/`：原始需求、Web 控制台需求和历史完成情况，仅作参考，当前行为以代码、测试和本 README 为准
