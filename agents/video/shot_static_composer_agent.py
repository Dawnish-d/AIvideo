"""Compose one 9:16 static shot as a storyboard, layered composite, or full frame."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agents.video.base_video_agent import VideoAgentError, VideoBaseAgent
from config import PROJECT_ID
from storage.file_store import ensure_dir, utc_now


CANVAS_WIDTH = 1080
CANVAS_HEIGHT = 1920
LAYOUTS = {"storyboard", "composite", "full_frame"}


class ShotStaticComposerAgent(VideoBaseAgent):
    agent_name = "ShotStaticComposerAgent"
    stage_id = "shot_static_composition"
    input_files = ["video_mvp/shot_table.json", "video_mvp/asset_registry.json"]
    output_files = ["video_mvp/composition_plan.json", "video_mvp/shot_previews"]

    def run(self, shot_id: str, layout: str = "storyboard") -> dict[str, Any]:
        if layout not in LAYOUTS:
            raise VideoAgentError(f"Unsupported layout: {layout}. Use storyboard, composite, or full_frame.")
        image_tools = self._image_tools()
        shot = self._shot(shot_id)
        registry = self.read_video_json("asset_registry.json")
        assets = registry.get("assets")
        if not isinstance(assets, list):
            raise VideoAgentError("asset_registry.json must contain an assets array.")

        subtitle = self._subtitle(shot, layout)
        if layout == "full_frame":
            source_frame_id = str(shot.get("source_frame_id") or shot_id)
            frame = self.video_dir / "shot_frames" / f"{source_frame_id}.png"
            if not frame.is_file():
                raise VideoAgentError(
                    f"Full-frame story image not found: {frame}. Add a PNG at video_mvp/shot_frames/{source_frame_id}.png first."
                )
            image, layers = self._compose_full_frame(frame, shot_id, shot, image_tools)
            missing: list[dict[str, str]] = []
        else:
            selected, missing = self._select_assets(shot, assets)
            if not any(selected.values()):
                raise VideoAgentError(
                    f"No usable image assets are available for {shot_id}. Generate scene, character, or prop images first."
                )
            if layout == "storyboard":
                image, layers = self._compose_storyboard(selected, missing, shot, subtitle, image_tools)
            else:
                image, layers = self._compose_composite(selected, image_tools)
        self._draw_subtitle(image, subtitle, image_tools)
        output = self.video_dir / "shot_previews" / f"{shot_id}_preview.png"
        ensure_dir(output.parent)
        image.convert("RGB").save(output, format="PNG")
        plan = {
            "project_id": str(registry.get("project_id") or PROJECT_ID),
            "shot_id": shot_id,
            "layout": layout,
            "canvas": {"width": CANVAS_WIDTH, "height": CANVAS_HEIGHT, "format": "vertical_9_16"},
            "layers": layers,
            "subtitle": subtitle,
            "missing_assets": missing,
            "output_path": self.project_relative(output),
            "created_at": utc_now(),
        }
        self.write_video_json(Path("composition_plans") / f"{shot_id}.json", plan)
        self.write_video_json("composition_plan.json", plan)
        return plan

    def _image_tools(self) -> tuple[Any, Any, Any]:
        try:
            from PIL import Image, ImageDraw, ImageFont
        except Exception as exc:
            raise VideoAgentError("Pillow is required for static shot composition. Install it with `pip install Pillow`.") from exc
        return Image, ImageDraw, ImageFont

    def _shot(self, shot_id: str) -> dict[str, Any]:
        shot_table = self.read_video_json("shot_table.json")
        shots = shot_table.get("shots")
        if not isinstance(shots, list):
            raise VideoAgentError("shot_table.json must contain a shots array.")
        for shot in shots:
            if isinstance(shot, dict) and shot.get("shot_id") == shot_id:
                return shot
        raise VideoAgentError(f"Shot ID not found: {shot_id}")

    def _select_assets(
        self,
        shot: dict[str, Any],
        assets: list[Any],
    ) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, str]]]:
        records = {str(item.get("asset_id")): item for item in assets if isinstance(item, dict) and item.get("asset_id")}
        selected: dict[str, list[dict[str, Any]]] = {"scene": [], "character": [], "prop": []}
        missing: list[dict[str, str]] = []
        for asset_type in selected:
            for asset_id in self._wanted_ids(shot, asset_type):
                record = records.get(asset_id)
                source = self._usable_path(record, asset_type)
                if source is None:
                    missing.append({"asset_id": asset_id, "asset_type": asset_type, "reason": "Image asset is missing or unusable."})
                    continue
                if len(selected[asset_type]) < 3:
                    selected[asset_type].append({"asset": record, "source": source})
        return selected, self._dedupe_missing(missing)

    def _wanted_ids(self, shot: dict[str, Any], asset_type: str) -> list[str]:
        required = [str(item) for item in shot.get("required_assets", []) if isinstance(item, str)]
        if asset_type == "scene":
            preferred = [item for item in required if item.startswith("scene_")]
            if not preferred:
                preferred = [str(shot.get("scene_id") or "")]
        elif asset_type == "character":
            preferred = [str(item) for item in shot.get("characters", []) if isinstance(item, str)]
        else:
            preferred = [str(item) for item in shot.get("props", []) if isinstance(item, str)]
        type_required = [item for item in required if item.startswith(f"{asset_type}_")]
        return self._dedupe([item for item in [*preferred, *type_required] if item])

    def _usable_path(self, record: Any, asset_type: str) -> Path | None:
        if not isinstance(record, dict) or record.get("asset_type") != asset_type or record.get("status") != "generated":
            return None
        value = str(record.get("file_path") or "").strip()
        if not value:
            return None
        path = Path(value)
        if not path.is_absolute():
            path = self.project_dir / path
        return path if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} else None

    def _compose_storyboard(
        self,
        selected: dict[str, list[dict[str, Any]]],
        missing: list[dict[str, str]],
        shot: dict[str, Any],
        subtitle: dict[str, Any],
        image_tools: tuple[Any, Any, Any],
    ) -> tuple[Any, list[dict[str, Any]]]:
        Image, ImageDraw, ImageFont = image_tools
        canvas = Image.new("RGBA", (CANVAS_WIDTH, CANVAS_HEIGHT), color=(20, 27, 40, 255))
        draw = ImageDraw.Draw(canvas)
        title_font = self._font(ImageFont, 42)
        label_font = self._font(ImageFont, 28)
        draw.rounded_rectangle((36, 32, 1044, 136), radius=20, fill=(37, 50, 70, 255))
        title = f"{shot.get('shot_id', '')} · {shot.get('duration_sec', 0)}s"
        draw.text((66, 51), title, fill=(239, 245, 255, 255), font=title_font)
        draw.text((66, 101), str(shot.get("location") or "Storyboard preview"), fill=(168, 189, 214, 255), font=label_font)
        layers: list[dict[str, Any]] = []
        self._draw_section_title(draw, "SCENE", 60, 160, label_font)
        self._draw_asset_cards(
            canvas,
            selected["scene"],
            self._missing_for_type(missing, "scene"),
            "scene",
            (60, 205, 960, 570),
            image_tools,
            layers,
        )
        self._draw_section_title(draw, "CHARACTERS", 60, 800, label_font)
        self._draw_asset_cards(
            canvas,
            selected["character"],
            self._missing_for_type(missing, "character"),
            "character",
            (60, 845, 960, 330),
            image_tools,
            layers,
        )
        self._draw_section_title(draw, "PROPS", 60, 1210, label_font)
        self._draw_asset_cards(
            canvas,
            selected["prop"],
            self._missing_for_type(missing, "prop"),
            "prop",
            (60, 1255, 960, 280),
            image_tools,
            layers,
        )
        draw.rounded_rectangle(
            (subtitle["x"], subtitle["y"], subtitle["x"] + subtitle["width"], subtitle["y"] + subtitle["height"]),
            radius=22,
            fill=(0, 0, 0, 168),
        )
        return canvas, layers

    def _compose_composite(
        self,
        selected: dict[str, list[dict[str, Any]]],
        image_tools: tuple[Any, Any, Any],
    ) -> tuple[Any, list[dict[str, Any]]]:
        Image, _, _ = image_tools
        canvas = Image.new("RGBA", (CANVAS_WIDTH, CANVAS_HEIGHT), color=(24, 31, 45, 255))
        layers: list[dict[str, Any]] = []
        if selected["scene"]:
            scene = selected["scene"][0]
            canvas.alpha_composite(self._cover(self._open_image(scene["source"], Image), (CANVAS_WIDTH, CANVAS_HEIGHT), Image))
            layers.append(self._layer("scene", scene, {"mode": "cover", "x": 0, "y": 0, "width": CANVAS_WIDTH, "height": CANVAS_HEIGHT}))
        if selected["character"]:
            character = selected["character"][0]
            resized = self._height_fit(self._open_image(character["source"], Image), 1200, Image)
            x = (CANVAS_WIDTH - resized.width) // 2
            y = 1750 - resized.height
            self._paste(canvas, resized, (x, y))
            layers.append(self._layer("character", character, {"mode": "contain", "x": x, "y": y, "width": resized.width, "height": resized.height, "bottom": 1750}))
        if selected["prop"]:
            prop = selected["prop"][0]
            resized = self._width_fit(self._open_image(prop["source"], Image), 250, Image)
            x = CANVAS_WIDTH - resized.width - 80
            y = min(1520, 1640 - resized.height - 24)
            self._paste(canvas, resized, (x, y))
            layers.append(self._layer("prop", prop, {"mode": "contain", "x": x, "y": y, "width": resized.width, "height": resized.height}))
        return canvas, layers

    def _compose_full_frame(
        self,
        source: Path,
        shot_id: str,
        shot: dict[str, Any],
        image_tools: tuple[Any, Any, Any],
    ) -> tuple[Any, list[dict[str, Any]]]:
        Image, _, _ = image_tools
        crop = shot.get("frame_crop") if isinstance(shot.get("frame_crop"), dict) else {}
        zoom = max(1.0, min(3.0, float(crop.get("zoom", 1.0))))
        focus_x = max(0.0, min(1.0, float(crop.get("focus_x", 0.5))))
        focus_y = max(0.0, min(1.0, float(crop.get("focus_y", 0.5))))
        canvas = self._focused_cover(
            self._open_image(source, Image),
            (CANVAS_WIDTH, CANVAS_HEIGHT),
            Image,
            zoom=zoom,
            focus_x=focus_x,
            focus_y=focus_y,
        )
        return canvas, [
            {
                "type": "shot_frame",
                "asset_id": f"{shot_id}_full_frame",
                "source_path": self.project_relative(source),
                "placement": {
                    "mode": "cover",
                    "x": 0,
                    "y": 0,
                    "width": CANVAS_WIDTH,
                    "height": CANVAS_HEIGHT,
                    "zoom": zoom,
                    "focus_x": focus_x,
                    "focus_y": focus_y,
                },
            }
        ]

    def _focused_cover(
        self,
        image: Any,
        size: tuple[int, int],
        image_module: Any,
        *,
        zoom: float,
        focus_x: float,
        focus_y: float,
    ) -> Any:
        target_width, target_height = size
        target_ratio = target_width / target_height
        source_ratio = image.width / image.height
        if source_ratio >= target_ratio:
            base_height = float(image.height)
            base_width = base_height * target_ratio
        else:
            base_width = float(image.width)
            base_height = base_width / target_ratio
        crop_width = max(1.0, base_width / zoom)
        crop_height = max(1.0, base_height / zoom)
        center_x = focus_x * image.width
        center_y = focus_y * image.height
        left = min(max(0.0, center_x - crop_width / 2), image.width - crop_width)
        top = min(max(0.0, center_y - crop_height / 2), image.height - crop_height)
        cropped = image.crop((round(left), round(top), round(left + crop_width), round(top + crop_height)))
        return cropped.resize(size, image_module.Resampling.LANCZOS)

    def _draw_asset_cards(
        self,
        canvas: Any,
        selections: list[dict[str, Any]],
        missing: list[dict[str, str]],
        asset_type: str,
        bounds: tuple[int, int, int, int],
        image_tools: tuple[Any, Any, Any],
        layers: list[dict[str, Any]],
    ) -> None:
        Image, ImageDraw, ImageFont = image_tools
        draw = ImageDraw.Draw(canvas)
        x, y, width, height = bounds
        cards: list[dict[str, Any] | dict[str, str]] = [*selections, *missing][:3]
        if not cards:
            cards = [{"asset_id": "missing", "asset_type": asset_type, "reason": "No asset requested."}]
        gap = 16
        card_width = (width - gap * (len(cards) - 1)) // len(cards)
        for index, card in enumerate(cards):
            left = x + index * (card_width + gap)
            card_box = (left, y, left + card_width, y + height)
            draw.rounded_rectangle(card_box, radius=18, fill=(39, 54, 76, 255), outline=(98, 131, 169, 255), width=2)
            if "source" not in card:
                draw.rounded_rectangle((left + 14, y + 14, left + card_width - 14, y + height - 14), radius=12, fill=(86, 48, 56, 255))
                text = f"MISSING\n{card['asset_id']}\n{asset_type}"
                draw.multiline_text((left + 24, y + height // 3), text, fill=(255, 220, 220, 255), font=self._font(ImageFont, 24), spacing=8)
                continue
            selection = card
            image_top = y + 14
            image_height = max(80, height - 92)
            image_box = (left + 14, image_top, card_width - 28, image_height)
            asset_image = self._contain(self._open_image(selection["source"], Image), (image_box[2], image_box[3]), Image)
            image_x = image_box[0] + (image_box[2] - asset_image.width) // 2
            image_y = image_box[1] + (image_box[3] - asset_image.height) // 2
            self._paste(canvas, asset_image, (image_x, image_y))
            asset = selection["asset"]
            name = str(asset.get("name") or asset["asset_id"])
            label = f"{asset['asset_id']} · {asset_type}\n{name}"[:90]
            draw.multiline_text((left + 16, y + height - 66), label, fill=(235, 242, 252, 255), font=self._font(ImageFont, 18), spacing=3)
            layers.append(
                self._layer(
                    asset_type,
                    selection,
                    {"mode": "storyboard_card", "x": left, "y": y, "width": card_width, "height": height},
                )
            )

    def _draw_section_title(self, draw: Any, title: str, x: int, y: int, font: Any) -> None:
        draw.text((x, y), title, fill=(126, 203, 255, 255), font=font)

    def _missing_for_type(self, missing: list[dict[str, str]], asset_type: str) -> list[dict[str, str]]:
        return [item for item in missing if item["asset_type"] == asset_type]

    def _layer(self, layer_type: str, selection: dict[str, Any], placement: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": layer_type,
            "asset_id": selection["asset"]["asset_id"],
            "source_path": self.project_relative(selection["source"]),
            "placement": placement,
        }

    def _open_image(self, path: Path, image_module: Any) -> Any:
        try:
            with image_module.open(path) as source:
                return source.convert("RGBA")
        except Exception as exc:
            raise VideoAgentError(f"Cannot open image asset: {path}. {type(exc).__name__}: {exc}") from exc

    def _cover(self, image: Any, size: tuple[int, int], image_module: Any) -> Any:
        width, height = size
        scale = max(width / image.width, height / image.height)
        resized = image.resize((round(image.width * scale), round(image.height * scale)), image_module.Resampling.LANCZOS)
        left = max(0, (resized.width - width) // 2)
        top = max(0, (resized.height - height) // 2)
        return resized.crop((left, top, left + width, top + height))

    def _contain(self, image: Any, size: tuple[int, int], image_module: Any) -> Any:
        width, height = size
        scale = min(width / image.width, height / image.height)
        return image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), image_module.Resampling.LANCZOS)

    def _height_fit(self, image: Any, height: int, image_module: Any) -> Any:
        return image.resize((max(1, round(image.width * height / image.height)), height), image_module.Resampling.LANCZOS)

    def _width_fit(self, image: Any, width: int, image_module: Any) -> Any:
        return image.resize((width, max(1, round(image.height * width / image.width))), image_module.Resampling.LANCZOS)

    def _paste(self, canvas: Any, image: Any, xy: tuple[int, int]) -> None:
        canvas.alpha_composite(image, dest=xy)

    def _subtitle(self, shot: dict[str, Any], layout: str) -> dict[str, Any]:
        if "subtitle" in shot:
            text = str(shot.get("subtitle") or "").strip()
        else:
            text = str(shot.get("voiceover") or shot.get("action") or "").strip()
        if layout == "storyboard":
            return {"text": text, "x": 60, "y": 1600, "width": 960, "height": 260}
        return {"text": text, "x": 60, "y": 1600, "width": 960, "height": 150}

    def _draw_subtitle(self, canvas: Any, subtitle: dict[str, Any], image_tools: tuple[Any, Any, Any]) -> None:
        text = subtitle["text"]
        if not text:
            return
        _, ImageDraw, ImageFont = image_tools
        draw = ImageDraw.Draw(canvas)
        x, y, width, height = (subtitle[key] for key in ("x", "y", "width", "height"))
        font = self._font(ImageFont, 38 if height > 200 else 44)
        block = "\n".join(self._wrap_text(text, 25 if height > 200 else 16)[:4 if height > 200 else 2])
        box = draw.multiline_textbbox((0, 0), block, font=font, spacing=8, align="center")
        text_x = x + (width - (box[2] - box[0])) // 2
        text_y = y + (height - (box[3] - box[1])) // 2
        if height <= 200:
            text_width = box[2] - box[0]
            text_height = box[3] - box[1]
            pad_x, pad_y = 30, 16
            pill = (
                text_x - pad_x,
                text_y - pad_y,
                text_x + text_width + pad_x,
                text_y + text_height + pad_y,
            )
            draw.rounded_rectangle(pill, radius=22, fill=(3, 7, 12, 112))
            draw.multiline_text(
                (text_x + 3, text_y + 4),
                block,
                fill=(0, 0, 0, 150),
                font=font,
                spacing=8,
                align="center",
                stroke_width=3,
                stroke_fill=(0, 0, 0, 150),
            )
            draw.multiline_text(
                (text_x, text_y),
                block,
                fill=(255, 255, 255, 255),
                font=font,
                spacing=8,
                align="center",
                stroke_width=3,
                stroke_fill=(12, 18, 24, 235),
            )
            return
        draw.multiline_text((text_x, text_y), block, fill=(255, 255, 255, 255), font=font, spacing=8, align="center")

    def _font(self, image_font: Any, size: int) -> Any:
        for path in [Path("C:/Windows/Fonts/msyh.ttc"), Path("C:/Windows/Fonts/simhei.ttf")]:
            if path.is_file():
                return image_font.truetype(str(path), size)
        return image_font.load_default()

    def _wrap_text(self, text: str, max_chars: int) -> list[str]:
        leading_punctuation = set("，。！？；：、,.!?;:）】》」』…")
        lines: list[str] = []
        start = 0
        while start < len(text):
            end = min(len(text), start + max_chars)
            while end < len(text) and text[end] in leading_punctuation:
                end += 1
            lines.append(text[start:end])
            start = end
        return lines or [""]

    def _dedupe(self, values: list[str]) -> list[str]:
        return list(dict.fromkeys(values))

    def _dedupe_missing(self, entries: list[dict[str, str]]) -> list[dict[str, str]]:
        result: list[dict[str, str]] = []
        seen: set[str] = set()
        for entry in entries:
            if entry["asset_id"] not in seen:
                seen.add(entry["asset_id"])
                result.append(entry)
        return result
