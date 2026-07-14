# ComfyUI 本地安装与配置说明

本文档用于把本项目的图片资产生成接入本机 ComfyUI。当前只支持最小 txt2img 生图，不包含 ControlNet、LoRA、图生图、图生视频、配音、剪辑或发布。

## 1. Windows 安装建议步骤

1. 安装 Python 3.10 或 3.11，并勾选 Add Python to PATH。
2. 安装 Git for Windows。
3. 建议把 ComfyUI 放在英文路径，例如 `D:\AI\ComfyUI`。
4. 下载并安装 ComfyUI：

```powershell
git clone https://github.com/comfyanonymous/ComfyUI.git D:\AI\ComfyUI
cd D:\AI\ComfyUI
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt
```

5. 把模型文件放到 ComfyUI 的模型目录，例如：

```text
D:\AI\ComfyUI\models\checkpoints\
```

## 2. 启动 ComfyUI

```powershell
cd D:\AI\ComfyUI
.\.venv\Scripts\python.exe main.py
```

默认访问地址：

```text
http://127.0.0.1:8188
```

## 3. 检查 ComfyUI 是否可访问

在本项目目录运行：

```powershell
python main.py --check-comfyui
```

如果失败，先确认 ComfyUI 终端还在运行、端口是 8188、`.env` 里的 `COMFYUI_BASE_URL` 没写错。

## 4. .env 配置

`.env.example` 已包含：

```text
COMFYUI_ENABLED=false
COMFYUI_BASE_URL=http://127.0.0.1:8188
COMFYUI_WORKFLOW_DIR=workflows/comfyui
IMAGE_BACKEND=mock
IMAGE_MODEL=sdxl
IMAGE_OUTPUT_FORMAT=png
```

默认建议先用 mock：

```powershell
python main.py --generate-assets --mock
```

真实 ComfyUI 生图：

```powershell
python main.py --generate-assets --backend comfyui
```

也可以在 `.env` 中设置：

```text
IMAGE_BACKEND=comfyui
```

然后运行：

```powershell
python main.py --generate-assets
```

## 5. workflow 示例

项目新增了最小 txt2img workflow：

```text
workflows/comfyui/basic_txt2img.json
```

它使用 ComfyUI API workflow 格式，包含：

- `CheckpointLoaderSimple`
- `CLIPTextEncode`
- `EmptyLatentImage`
- `KSampler`
- `VAEDecode`
- `SaveImage`

注意：示例中的 checkpoint 名称是：

```text
sd_xl_base_1.0.safetensors
```

如果你的 ComfyUI 模型文件名不同，请修改 `workflows/comfyui/basic_txt2img.json` 里的 `ckpt_name`，否则 ComfyUI 会返回模型找不到的错误。

## 6. mock 模式和 comfyui 模式区别

mock 模式：

- 不连接 ComfyUI。
- 不需要显卡。
- 优先生成 PNG 占位图。
- 没有 Pillow 时自动生成 JSON 占位文件。
- 用于检查目录、路径和 `asset_registry.json` 更新流程。

comfyui 模式：

- 连接 `COMFYUI_BASE_URL`。
- 读取 `COMFYUI_WORKFLOW_DIR/basic_txt2img.json`。
- 把 `visual_prompts.json` 中的提示词写入 workflow。
- 提交到 ComfyUI `/prompt`。
- 轮询 `/history/{prompt_id}`。
- 从 `/view` 下载生成图片到 `projects/novel_001/video_mvp/generated_assets/`。
- 每个资产单独记录成功或失败，不会因为某个资产失败就中断整个 registry 更新。

## 7. 常见错误

### 端口 8188 不通

先运行：

```powershell
python main.py --check-comfyui
```

如果返回 connection error，通常是 ComfyUI 没启动、端口不是 8188，或防火墙/地址配置有问题。

### COMFYUI_BASE_URL 配错

`.env` 中应写普通 URL：

```text
COMFYUI_BASE_URL=http://127.0.0.1:8188
```

不要写 Markdown 链接格式，也不要带多余括号。

### checkpoint 找不到

修改：

```text
workflows/comfyui/basic_txt2img.json
```

把 `ckpt_name` 改成你本机 `ComfyUI\models\checkpoints\` 里真实存在的模型文件名。

### 没有显卡或显存不足

先用 mock 跑通项目。真实生图时可以降低 workflow 里的 `width`、`height`、`steps`，或换更小模型。

### Pillow 未安装

只影响 mock PNG 占位图。未安装时会自动生成 JSON 占位文件。需要 PNG 占位图可运行：

```powershell
python -m pip install Pillow
```

### 路径包含中文或空格

ComfyUI 和模型目录建议使用英文路径，例如 `D:\AI\ComfyUI`。项目输出文件名会做 Windows 安全化处理。
