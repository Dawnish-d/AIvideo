from __future__ import annotations

import os
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT_DIR / ".env")
    load_dotenv(ROOT_DIR / ".env.local", override=True)
except Exception:
    pass

PROJECT_ID = "novel_001"
DEFAULT_MODEL = "gpt-4.1-mini"
API_MODES = {"auto", "responses", "chat_completions"}
IMAGE_BACKENDS = {"mock", "comfyui"}
IMAGE_OUTPUT_FORMATS = {"png", "jpg", "jpeg", "webp"}

INPUT_PATH = Path(os.environ.get("AI_NOVEL_INPUT_PATH", ROOT_DIR / "input" / "project_input.json"))
PROJECTS_DIR = Path(os.environ.get("AI_NOVEL_PROJECTS_DIR", ROOT_DIR / "projects"))
PROJECT_DIR = PROJECTS_DIR / PROJECT_ID

AGENT_STAGE_IDS = [
    "story_bible",
    "character",
    "outline",
    "chapter_writer",
    "reviewer",
    "reviser",
    "adaptation",
]

ALL_STAGE_IDS = AGENT_STAGE_IDS + ["validate", "diagnose"]

STAGE_AGENT_NAMES = {
    "story_bible": "StoryBibleBuilderAgent",
    "character": "CharacterBuilderAgent",
    "outline": "OutlinePlannerAgent",
    "chapter_writer": "ChapterWriterAgent",
    "reviewer": "ReviewerAgent",
    "reviser": "ReviserAgent",
    "adaptation": "AdaptationExtractorAgent",
    "validate": "ValidateProject",
    "diagnose": "DiagnoseProject",
}

REQUIRED_INPUT_FIELDS = [
    "mode",
    "genre",
    "basic_idea",
    "main_character",
    "style",
    "target_reader",
    "adaptation_priority",
    "chapter_count",
    "forbidden_elements",
]

REQUIRED_PROJECT_FILES = [
    "project_config.json",
    "run_manifest.json",
    "story_bible.json",
    "characters/character_001.json",
    "outlines/chapter_001_outline.json",
    "chapters/chapter_001/draft_v1.md",
    "chapters/chapter_001/review_v1.json",
    "chapters/chapter_001/final.md",
    "chapters/chapter_001/adaptation_scene.json",
    "adaptation/asset_requirements.json",
    "logs/generation_log.jsonl",
    "logs/prompt_history.jsonl",
    "logs/llm_raw_responses.jsonl",
    "logs/validation_log.jsonl",
    "logs/error_report.md",
    "debug/diagnostic_report.md",
]

JSON_SCHEMA_MAP = {
    "project_config.json": "project_config_schema.json",
    "run_manifest.json": "run_manifest_schema.json",
    "story_bible.json": "story_bible_schema.json",
    "characters/character_001.json": "character_schema.json",
    "outlines/chapter_001_outline.json": "chapter_outline_schema.json",
    "chapters/chapter_001/review_v1.json": "review_report_schema.json",
    "chapters/chapter_001/adaptation_scene.json": "adaptation_scene_schema.json",
    "adaptation/asset_requirements.json": "asset_requirement_schema.json",
}

VIDEO_MVP_REQUIRED_FILES = [
    "video_mvp/source_event_ledger.json",
    "video_mvp/source_event_ledger_review.json",
    "video_mvp/platform_script.json",
    "video_mvp/platform_script_review.json",
    "video_mvp/platform_script_semantic_review.json",
    "video_mvp/cold_audience_review.json",
    "video_mvp/shot_table.json",
    "video_mvp/shot_frame_prompts.json",
    "video_mvp/shot_frame_registry.json",
    "video_mvp/shot_visual_readiness_review.json",
    "video_mvp/asset_registry.json",
    "video_mvp/visual_prompts.json",
    "video_mvp/video_mvp_manifest.json",
]

VIDEO_MVP_JSON_SCHEMA_MAP = {
    "video_mvp/source_event_ledger.json": "source_event_ledger.schema.json",
    "video_mvp/source_event_ledger_review.json": "source_event_ledger_review.schema.json",
    "video_mvp/platform_script.json": "platform_script.schema.json",
    "video_mvp/platform_script_review.json": "platform_script_review.schema.json",
    "video_mvp/platform_script_semantic_review.json": "platform_script_semantic_review.schema.json",
    "video_mvp/cold_audience_review.json": "cold_audience_review.schema.json",
    "video_mvp/shot_table.json": "shot_table.schema.json",
    "video_mvp/shot_frame_prompts.json": "shot_frame_prompts.schema.json",
    "video_mvp/shot_frame_registry.json": "shot_frame_registry.schema.json",
    "video_mvp/shot_visual_readiness_review.json": "shot_visual_readiness_review.schema.json",
    "video_mvp/asset_registry.json": "asset_registry.schema.json",
    "video_mvp/visual_prompts.json": "visual_prompts.schema.json",
    "video_mvp/video_mvp_manifest.json": "video_mvp_manifest.schema.json",
}


def get_model_name() -> str:
    return os.environ.get("OPENAI_MODEL", DEFAULT_MODEL)


def get_openai_base_url() -> str | None:
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
    return base_url or None


def get_api_mode() -> str:
    mode = os.environ.get("OPENAI_API_MODE", "auto").strip().lower() or "auto"
    if mode not in API_MODES:
        allowed = ", ".join(sorted(API_MODES))
        raise ValueError(f"OPENAI_API_MODE must be one of: {allowed}")
    return mode


def get_comfyui_enabled() -> bool:
    value = os.environ.get("COMFYUI_ENABLED", "false").strip().lower()
    return value in {"1", "true", "yes", "on"}


def get_comfyui_base_url() -> str:
    return os.environ.get("COMFYUI_BASE_URL", "http://127.0.0.1:8188").strip() or "http://127.0.0.1:8188"


def get_comfyui_workflow_dir() -> Path:
    value = os.environ.get("COMFYUI_WORKFLOW_DIR", "workflows/comfyui").strip() or "workflows/comfyui"
    path = Path(value)
    return path if path.is_absolute() else ROOT_DIR / path


def get_image_backend() -> str:
    backend = os.environ.get("IMAGE_BACKEND", "mock").strip().lower() or "mock"
    if backend not in IMAGE_BACKENDS:
        allowed = ", ".join(sorted(IMAGE_BACKENDS))
        raise ValueError(f"IMAGE_BACKEND must be one of: {allowed}")
    return backend


def get_image_model() -> str:
    return os.environ.get("IMAGE_MODEL", "sdxl").strip() or "sdxl"


def get_image_output_format() -> str:
    output_format = os.environ.get("IMAGE_OUTPUT_FORMAT", "png").strip().lower() or "png"
    if output_format not in IMAGE_OUTPUT_FORMATS:
        allowed = ", ".join(sorted(IMAGE_OUTPUT_FORMATS))
        raise ValueError(f"IMAGE_OUTPUT_FORMAT must be one of: {allowed}")
    return output_format
