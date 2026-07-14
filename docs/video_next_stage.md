# 视频下一阶段：可复现单镜头闭环

本阶段把已有的镜头表和图片资产延伸为可复现的单镜头结果：按镜头批量生成资产、1080×1920 分镜预览、5 秒 H.264 MP4，以及规则质检报告。它不包含图生视频、LoRA、ControlNet、角色训练、真实配音、BGM、多镜头剪辑或自动发布。

## 1. 工作区本地依赖

依赖安装在项目根目录的 `.workspace_deps/`，不修改系统 Python 或系统 PATH：

```text
.workspace_deps/
├── venv/
├── ffmpeg/
└── README.md
```

首次创建虚拟环境并安装依赖：

```powershell
python -m venv .workspace_deps/venv
.\.workspace_deps\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pytest Pillow
```

也可以不激活，直接使用本地解释器：

```powershell
& .\.workspace_deps\venv\Scripts\python.exe -m pytest -q
```

ComfyUI 仍是外部可选服务。本轮只做连接检查，不会自动安装它：

```powershell
python main.py --check-comfyui
```

## 2. FFmpeg 与 `FFMPEG_BINARY`

渲染器优先使用 `FFMPEG_BINARY`，未配置时才使用 PATH 中的 `ffmpeg`。检查方式：

```powershell
ffmpeg -version
```

工作区已放置 FFmpeg 时，Windows 可这样运行：

```powershell
$env:FFMPEG_BINARY="$PWD\.workspace_deps\ffmpeg\bin\ffmpeg.exe"
python main.py --render-shot --shot-id shot_001 --motion slow_zoom_in
```

如果两者都不可用，`--render-shot` 会清晰失败，并写入 `shot_render_manifest.json` 的 `status: failed` 与错误信息；其他命令和 pytest 不受影响。

## 3. 新增与增强命令

```powershell
python main.py --generate-assets --mock --shot-id shot_001
python main.py --generate-assets --mock --shot-id shot_001 --asset-type prop
python main.py --generate-assets --mock --shot-id shot_001 --asset-id prop_001
python main.py --generate-assets --mock --shot-id shot_001 --limit 2

python main.py --video-clean
python main.py --video-clean --include-legacy-video

python main.py --compose-shot --shot-id shot_001
python main.py --compose-shot --shot-id shot_001 --layout storyboard
python main.py --compose-shot --shot-id shot_001 --layout composite

python main.py --render-shot --shot-id shot_001 --motion none
python main.py --render-shot --shot-id shot_001 --motion slow_zoom_in
python main.py --review-shot --shot-id shot_001
```

### 按镜头生成资产

`--shot-id` 会先读取 `shot_table.json` 中该镜头的 `required_assets`，然后再应用 `--asset-type`、`--asset-id` 与 `--limit`。`--asset-id` 必须属于该镜头；未知镜头或不属于镜头的资产都会明确失败。角色、场景和道具生成图片，audio 仍标记为 `skipped`。

每个资产会在 `asset_registry.json` 写入 `generation_params`。ComfyUI seed 由资产 ID 与提示词稳定推导，方便复现。

### 清理范围

默认 `--video-clean` 仅清理当前主链路临时产物：generated assets、preview、rendered shots、composition plan、render manifest 与 quality report。它保留 `shot_table.json`、`asset_registry.json`、`visual_prompts.json` 和 `video_mvp_manifest.json`。

`--include-legacy-video` 额外删除旧模块遗留的 `shot_plan.json`、`missing_assets.json`、`shot_review.json`、`final_video_plan.json`、`composition_*.json` 和名称含 `legacy` 的产物。重复执行安全。

## 4. storyboard 与 composite 预览

`--compose-shot` 默认使用 `storyboard`，输出仍为：

```text
video_mvp/composition_plan.json
video_mvp/shot_previews/shot_001_preview.png
```

两种布局均为 1080×1920 PNG，并在 `composition_plan.json` 的 `layout` 字段中记录。

- `storyboard`：顶部镜头标题与时长、场景大卡、角色卡、道具卡、底部字幕。每张卡显示图片、asset ID、类型和名称；缺失资产会显示 missing 卡并写入 `missing_assets`。
- `composite`：保留场景 cover、角色居中偏下、道具前景和底部字幕的叠图规则。

没有任何可用图片时，合成会返回明确错误；只缺少部分资产时会继续生成预览。该步骤依赖 Pillow。

## 5. 渲染与质检

`--render-shot` 固定导出 5 秒、25 fps、1080×1920、H.264 MP4、无音频。`--motion none` 是默认行为；`slow_zoom_in` 使用 FFmpeg 的 `zoompan` 产生轻微推近，不引入 MoviePy 或图生视频。

manifest 会记录：

```json
{
  "motion": {
    "type": "slow_zoom_in",
    "duration_sec": 5,
    "fps": 25
  }
}
```

`--review-shot` 使用以下互不混淆的规则检查：

```text
shot_exists
composition_plan_exists
composition_layer_files_exist
shot_required_assets_ready
preview_exists
render_manifest_exists
render_status
rendered_video_exists
subtitle_exists
```

`composition_layer_files_exist` 只检查 composition plan 中实际参与的 layers；`shot_required_assets_ready` 才检查该 shot 的完整 `required_assets`。audio skipped 是信息性状态，不造成失败。渲染 manifest 为 failed 时，整体报告必为 failed；缺少 FFmpeg 会给出 `Install FFmpeg or set FFMPEG_BINARY.` 建议。

Web 视频页会显示预览 PNG、MP4 本地链接、质检状态/分数/检查项/建议，以及渲染失败原因和 `FFMPEG_BINARY` 指引。

## 6. 推荐执行顺序

```powershell
python main.py --video-clean --include-legacy-video
python main.py --video-mvp --mock
python main.py --generate-assets --mock --shot-id shot_001
python main.py --compose-shot --shot-id shot_001 --layout storyboard
python main.py --render-shot --shot-id shot_001 --motion slow_zoom_in
python main.py --review-shot --shot-id shot_001
```

ComfyUI 小批量示例：

```powershell
python main.py --check-comfyui
python main.py --generate-assets --backend comfyui --shot-id shot_001
python main.py --compose-shot --shot-id shot_001 --layout storyboard
python main.py --render-shot --shot-id shot_001 --motion slow_zoom_in
python main.py --review-shot --shot-id shot_001
```

## 7. 常见错误排查

| 现象 | 处理方式 |
| --- | --- |
| `Shot ID not found` | 检查 `shot_table.json` 中的镜头 ID，并先运行 `--video-mvp --mock`。 |
| `does not belong to shot` | `--asset-id` 必须包含在该镜头的 `required_assets` 中。 |
| Pillow 错误 | 使用 `.workspace_deps/venv` 安装 `Pillow`，然后重新合成。 |
| FFmpeg 未找到 | 设置 `FFMPEG_BINARY` 为 `.workspace_deps/ffmpeg/bin/ffmpeg.exe`，或将 FFmpeg 加到 PATH。 |
| `render_status` failed | 查看 render manifest 的 error；若为 FFmpeg 错误，安装 FFmpeg 或配置 `FFMPEG_BINARY`。 |
| 质检 `shot_required_assets_ready` warning | 生成该 shot 缺失的角色、场景或道具；audio skipped 无需处理。 |
| ComfyUI connection error | 启动本机 ComfyUI，并检查 `COMFYUI_BASE_URL`。 |
