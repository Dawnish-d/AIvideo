from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from config import IMAGE_BACKENDS, get_comfyui_base_url, get_comfyui_workflow_dir, get_image_backend
from storage.file_store import ensure_parent, utc_now, write_json


class ComfyUIClient:
    def __init__(
        self,
        base_url: str | None = None,
        backend: str | None = None,
        mock: bool | None = None,
        workflow_dir: str | Path | None = None,
        timeout: float = 3.0,
        max_wait_seconds: float = 300.0,
        poll_interval: float = 1.0,
    ) -> None:
        if mock is not None:
            backend = "mock" if mock else "comfyui"
        self.backend = (backend or get_image_backend()).strip().lower() or "mock"
        if self.backend not in IMAGE_BACKENDS:
            allowed = ", ".join(sorted(IMAGE_BACKENDS))
            raise ValueError(f"IMAGE_BACKEND must be one of: {allowed}")

        self.mock = self.backend == "mock"
        self.base_url = self._normalize_base_url(base_url or get_comfyui_base_url())
        self.workflow_dir = Path(workflow_dir) if workflow_dir is not None else get_comfyui_workflow_dir()
        self.timeout = timeout
        self.max_wait_seconds = max_wait_seconds
        self.poll_interval = poll_interval
        self.client_id = str(uuid.uuid4())

    def health_check(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "base_url": self.base_url,
            "ok": False,
            "status": "unavailable",
            "status_code": None,
            "error_message": "",
        }
        try:
            request = urllib.request.Request(
                self.base_url,
                headers={"User-Agent": "ai-novel-system-comfyui-check/1.0"},
            )
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status_code = int(response.getcode())
            result["status_code"] = status_code
            result["ok"] = 200 <= status_code < 400
            result["status"] = "available" if result["ok"] else "http_error"
            if not result["ok"]:
                result["error_message"] = f"ComfyUI responded with HTTP {status_code}."
            return result
        except ValueError as exc:
            result["status"] = "invalid_url"
            result["error_message"] = (
                f"COMFYUI_BASE_URL is invalid: {self.base_url}. "
                f"Expected something like http://127.0.0.1:8188. Details: {exc}"
            )
            return result
        except urllib.error.HTTPError as exc:
            result["status"] = "http_error"
            result["status_code"] = int(exc.code)
            result["error_message"] = (
                f"Connected to {self.base_url}, but ComfyUI returned HTTP {exc.code}. "
                "Check whether COMFYUI_BASE_URL points to the ComfyUI server."
            )
            return result
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            result["status"] = "connection_error"
            result["error_message"] = (
                f"Cannot connect to ComfyUI at {self.base_url}. "
                "ComfyUI may not be running, port 8188 may be blocked, or COMFYUI_BASE_URL may be wrong. "
                f"Details: {reason}"
            )
            return result
        except Exception as exc:  # pragma: no cover - defensive guard for local network oddities.
            result["status"] = "unknown_error"
            result["error_message"] = f"Unexpected ComfyUI health check error: {type(exc).__name__}: {exc}"
            return result

    def generate_image(
        self,
        prompt: str,
        output_path: str | Path,
        workflow_name: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> Path:
        params = params or {}
        if self.mock:
            return self.generate_mock_image(
                asset_id=str(params.get("asset_id") or Path(output_path).stem),
                asset_type=str(params.get("asset_type") or "asset"),
                output_path=output_path,
                width=int(params.get("width", 1024)),
                height=int(params.get("height", 576)),
            )

        health = self.health_check()
        if not health["ok"]:
            raise RuntimeError(
                "ComfyUI is not reachable. Please run `python main.py --check-comfyui` first. "
                f"base_url={health['base_url']}; status={health['status']}; "
                f"reason={health['error_message']}"
            )

        target = self._target_output_path(output_path)
        workflow = self._load_workflow(workflow_name or "basic_txt2img")
        prepared_workflow = self._prepare_workflow(workflow, prompt, target, params)
        prompt_id = self._queue_prompt(prepared_workflow)
        history = self._wait_for_history(prompt_id, float(params.get("timeout", self.max_wait_seconds)))
        image_info = self._first_output_image(history, prompt_id)
        if image_info is None:
            raise RuntimeError(
                "ComfyUI finished the workflow but did not return an image output. "
                f"prompt_id={prompt_id}; status={self._history_status_text(history, prompt_id)}"
            )
        self._download_image(image_info, target)
        return target

    def generate_mock_image(
        self,
        asset_id: str,
        asset_type: str,
        output_path: str | Path,
        width: int = 1024,
        height: int = 576,
    ) -> Path:
        target = Path(output_path)
        if target.suffix.lower() == ".json":
            return self._write_mock_json(asset_id, asset_type, target)
        if not target.suffix:
            target = target.with_suffix(".png")

        try:
            from PIL import Image, ImageDraw, ImageFont
        except Exception:
            return self._write_mock_json(asset_id, asset_type, target.with_suffix(".json"))

        ensure_parent(target)
        width = max(64, width)
        height = max(64, height)
        image = Image.new("RGB", (width, height), color=(35, 43, 57))
        draw = ImageDraw.Draw(image)
        margin = max(16, min(width, height) // 16)
        draw.rectangle((margin, margin, width - margin, height - margin), outline=(126, 203, 255), width=4)
        draw.rectangle((margin * 2, margin * 2, width - margin * 2, height - margin * 2), fill=(47, 56, 74))
        font = ImageFont.load_default()
        lines = [
            "MOCK IMAGE ASSET",
            f"asset_id: {asset_id}",
            f"asset_type: {asset_type}",
            f"generated_at: {utc_now()}",
        ]
        y = max(margin * 4, height // 3)
        for line in lines:
            draw.text((120, y), line, fill=(238, 242, 255), font=font)
            y += 48
        image.save(target)
        return target

    def _write_mock_json(self, asset_id: str, asset_type: str, output_path: Path) -> Path:
        return write_json(
            output_path,
            {
                "mock": True,
                "kind": "image_asset_placeholder",
                "asset_id": asset_id,
                "asset_type": asset_type,
                "created_at": utc_now(),
                "note": "Pillow is not installed or JSON output was requested, so this file is a placeholder.",
            },
        )

    def _load_workflow(self, workflow_name: str) -> dict[str, Any]:
        workflow_path = Path(workflow_name)
        if workflow_path.suffix.lower() != ".json":
            workflow_path = workflow_path.with_suffix(".json")
        if not workflow_path.is_absolute():
            workflow_path = self.workflow_dir / workflow_path
        if not workflow_path.exists():
            raise FileNotFoundError(
                f"ComfyUI workflow file not found: {workflow_path}. "
                "Set COMFYUI_WORKFLOW_DIR or add workflows/comfyui/basic_txt2img.json."
            )
        try:
            data = json.loads(workflow_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(f"Cannot read ComfyUI workflow JSON: {workflow_path}. {type(exc).__name__}: {exc}") from exc
        if not isinstance(data, dict):
            raise RuntimeError(f"ComfyUI workflow must be a JSON object: {workflow_path}")
        return data

    def _prepare_workflow(
        self,
        workflow: dict[str, Any],
        prompt: str,
        output_path: Path,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        workflow = json.loads(json.dumps(workflow))
        negative_prompt = str(
            params.get("negative_prompt")
            or "text, watermark, logo, blurry, low quality, distorted anatomy"
        )
        positive_node_ids, negative_node_ids = self._ksampler_prompt_node_ids(workflow)

        clip_text_nodes = [
            node_id
            for node_id, node in workflow.items()
            if isinstance(node, dict) and node.get("class_type") == "CLIPTextEncode"
        ]
        if not positive_node_ids and clip_text_nodes:
            positive_node_ids = [clip_text_nodes[0]]
        if not negative_node_ids and len(clip_text_nodes) > 1:
            negative_node_ids = [clip_text_nodes[1]]

        for node_id in positive_node_ids:
            self._set_node_input(workflow, node_id, "text", prompt)
        for node_id in negative_node_ids:
            self._set_node_input(workflow, node_id, "text", negative_prompt)

        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            class_type = node.get("class_type")
            inputs = node.setdefault("inputs", {})
            if not isinstance(inputs, dict):
                continue
            if class_type == "CheckpointLoaderSimple" and params.get("checkpoint"):
                inputs["ckpt_name"] = str(params["checkpoint"])
            elif class_type == "CheckpointLoaderSimple":
                image_model = str(params.get("image_model") or "")
                if image_model.lower().endswith((".ckpt", ".safetensors", ".pt")):
                    inputs["ckpt_name"] = image_model
            elif class_type == "EmptyLatentImage":
                inputs["width"] = int(params.get("width", inputs.get("width", 768)))
                inputs["height"] = int(params.get("height", inputs.get("height", 432)))
                inputs["batch_size"] = int(params.get("batch_size", inputs.get("batch_size", 1)))
            elif class_type == "KSampler":
                inputs["seed"] = int(params.get("seed", inputs.get("seed") or self._default_seed()))
                inputs["steps"] = int(params.get("steps", inputs.get("steps", 20)))
                inputs["cfg"] = float(params.get("cfg", inputs.get("cfg", 7.0)))
                inputs["sampler_name"] = str(params.get("sampler_name", inputs.get("sampler_name", "euler")))
                inputs["scheduler"] = str(params.get("scheduler", inputs.get("scheduler", "normal")))
                inputs["denoise"] = float(params.get("denoise", inputs.get("denoise", 1.0)))
            elif class_type == "SaveImage":
                inputs["filename_prefix"] = str(
                    params.get("filename_prefix")
                    or f"ai_novel_{output_path.stem}"
                )
        return workflow

    def _ksampler_prompt_node_ids(self, workflow: dict[str, Any]) -> tuple[list[str], list[str]]:
        positive: list[str] = []
        negative: list[str] = []
        for node in workflow.values():
            if not isinstance(node, dict) or node.get("class_type") != "KSampler":
                continue
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            positive.extend(self._linked_node_ids(inputs.get("positive")))
            negative.extend(self._linked_node_ids(inputs.get("negative")))
        return positive, negative

    def _linked_node_ids(self, value: Any) -> list[str]:
        if isinstance(value, list) and value:
            return [str(value[0])]
        return []

    def _set_node_input(self, workflow: dict[str, Any], node_id: str, key: str, value: Any) -> None:
        node = workflow.get(str(node_id))
        if not isinstance(node, dict):
            return
        inputs = node.setdefault("inputs", {})
        if isinstance(inputs, dict):
            inputs[key] = value

    def _queue_prompt(self, workflow: dict[str, Any]) -> str:
        response = self._post_json(
            "/prompt",
            {
                "prompt": workflow,
                "client_id": self.client_id,
            },
        )
        prompt_id = str(response.get("prompt_id") or "").strip()
        if not prompt_id:
            raise RuntimeError(f"ComfyUI /prompt response did not include prompt_id: {response}")
        return prompt_id

    def _wait_for_history(self, prompt_id: str, max_wait_seconds: float) -> dict[str, Any]:
        deadline = time.monotonic() + max_wait_seconds
        last_history: dict[str, Any] = {}
        while time.monotonic() < deadline:
            last_history = self._get_json(f"/history/{urllib.parse.quote(prompt_id)}")
            item = last_history.get(prompt_id) if isinstance(last_history, dict) else None
            if isinstance(item, dict):
                status_text = self._history_status_text(last_history, prompt_id).lower()
                if "error" in status_text:
                    raise RuntimeError(f"ComfyUI workflow failed: {self._history_error_text(last_history, prompt_id)}")
                outputs = item.get("outputs")
                if isinstance(outputs, dict) and outputs:
                    return last_history
                status = item.get("status")
                if isinstance(status, dict) and status.get("completed") is True:
                    return last_history
            time.sleep(self.poll_interval)
        raise TimeoutError(
            f"Timed out waiting for ComfyUI image after {max_wait_seconds:.0f}s. "
            f"prompt_id={prompt_id}; last_status={self._history_status_text(last_history, prompt_id)}"
        )

    def _first_output_image(self, history: dict[str, Any], prompt_id: str) -> dict[str, Any] | None:
        item = history.get(prompt_id)
        if not isinstance(item, dict):
            return None
        outputs = item.get("outputs")
        if not isinstance(outputs, dict):
            return None
        for output in outputs.values():
            if not isinstance(output, dict):
                continue
            images = output.get("images")
            if isinstance(images, list) and images:
                image = images[0]
                return image if isinstance(image, dict) else None
        return None

    def _download_image(self, image_info: dict[str, Any], output_path: Path) -> None:
        filename = str(image_info.get("filename") or "").strip()
        if not filename:
            raise RuntimeError(f"ComfyUI image output is missing filename: {image_info}")
        query = urllib.parse.urlencode(
            {
                "filename": filename,
                "subfolder": str(image_info.get("subfolder") or ""),
                "type": str(image_info.get("type") or "output"),
            }
        )
        data = self._get_bytes(f"/view?{query}")
        target = ensure_parent(output_path)
        target.write_bytes(data)

    def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "ai-novel-system-comfyui-client/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"ComfyUI HTTP {exc.code} for {path}: {details}") from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise RuntimeError(f"Cannot connect to ComfyUI at {self.base_url}{path}: {reason}") from exc

    def _get_json(self, path: str) -> dict[str, Any]:
        data = self._get_bytes(path)
        try:
            decoded = json.loads(data.decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(f"ComfyUI returned invalid JSON for {path}: {type(exc).__name__}: {exc}") from exc
        return decoded if isinstance(decoded, dict) else {}

    def _get_bytes(self, path: str) -> bytes:
        request = urllib.request.Request(
            self.base_url + path,
            headers={"User-Agent": "ai-novel-system-comfyui-client/1.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"ComfyUI HTTP {exc.code} for {path}: {details}") from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise RuntimeError(f"Cannot connect to ComfyUI at {self.base_url}{path}: {reason}") from exc

    def _history_status_text(self, history: dict[str, Any], prompt_id: str) -> str:
        item = history.get(prompt_id) if isinstance(history, dict) else None
        if not isinstance(item, dict):
            return "waiting"
        status = item.get("status")
        if not isinstance(status, dict):
            return "unknown"
        return str(status.get("status_str") or status.get("completed") or "unknown")

    def _history_error_text(self, history: dict[str, Any], prompt_id: str) -> str:
        item = history.get(prompt_id) if isinstance(history, dict) else None
        if not isinstance(item, dict):
            return "No ComfyUI history item was returned."
        status = item.get("status")
        if not isinstance(status, dict):
            return str(item)
        messages = status.get("messages")
        return json.dumps(messages, ensure_ascii=False) if messages else json.dumps(status, ensure_ascii=False)

    def _target_output_path(self, output_path: str | Path) -> Path:
        target = Path(output_path)
        return target if target.suffix else target.with_suffix(".png")

    def _default_seed(self) -> int:
        return int(time.time() * 1000) % 1_000_000_000_000_000

    def _normalize_base_url(self, base_url: str) -> str:
        normalized = base_url.strip()
        while normalized.endswith("/"):
            normalized = normalized[:-1]
        return normalized or "http://127.0.0.1:8188"
