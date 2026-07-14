from __future__ import annotations

from pathlib import Path
from typing import Any

from config import ROOT_DIR
from llm_client import LLMResult, call_llm
from storage.file_store import read_json, read_text, write_json
from tools.validate_project import validate_with_schema


class VideoAgentError(RuntimeError):
    pass


class VideoBaseAgent:
    agent_name = "VideoBaseAgent"
    stage_id = ""
    input_files: list[str] = []
    output_files: list[str] = []

    def __init__(self, project_dir: str | Path, video_dir: str | Path | None = None, use_mock: bool = True) -> None:
        self.project_dir = Path(project_dir)
        self.video_dir = Path(video_dir) if video_dir is not None else self.project_dir / "video_mvp"
        self.use_mock = use_mock

    def project_path(self, rel_path: str | Path) -> Path:
        return self.project_dir / rel_path

    def video_path(self, rel_path: str | Path) -> Path:
        return self.video_dir / rel_path

    def read_project_json(self, rel_path: str | Path) -> Any:
        return read_json(self.project_path(rel_path))

    def read_video_json(self, rel_path: str | Path) -> Any:
        return read_json(self.video_path(rel_path))

    def write_video_json(self, rel_path: str | Path, data: Any) -> Path:
        return write_json(self.video_path(rel_path), data)

    def project_relative(self, path: str | Path) -> str:
        target = Path(path)
        if not target.is_absolute():
            target = self.project_dir / target
        return target.relative_to(self.project_dir).as_posix()

    def prompt_text(self, filename: str) -> str:
        return read_text(ROOT_DIR / "prompts" / filename)

    def schema_data(self, filename: str) -> dict[str, Any]:
        schema = read_json(ROOT_DIR / "schemas" / filename)
        return schema if isinstance(schema, dict) else {}

    def call_llm_json_with_schema(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_filename: str,
    ) -> dict[str, Any]:
        result = call_llm(
            self.agent_name,
            self.stage_id,
            system_prompt,
            user_prompt,
            expect_json=True,
            project_dir=str(self.project_dir),
            use_mock=False,
        )
        data = self._validated_llm_json(result, schema_filename)
        if data is not None:
            return data

        retry_prompt = self._schema_retry_prompt(user_prompt, result, schema_filename)
        retry_result = call_llm(
            self.agent_name,
            self.stage_id,
            system_prompt,
            retry_prompt,
            expect_json=True,
            project_dir=str(self.project_dir),
            use_mock=False,
        )
        data = self._validated_llm_json(retry_result, schema_filename)
        if data is None:
            raise VideoAgentError(retry_result.error or f"LLM output failed {schema_filename} validation.")
        return data

    def _validated_llm_json(self, result: LLMResult, schema_filename: str) -> dict[str, Any] | None:
        if result.error:
            raise VideoAgentError(result.error)
        if not result.parse_success or result.parsed_json is None:
            return None
        errors = validate_with_schema(result.parsed_json, self.schema_data(schema_filename))
        if errors:
            return None
        return result.parsed_json

    def _schema_retry_prompt(self, user_prompt: str, result: LLMResult, schema_filename: str) -> str:
        previous_output = result.raw_text
        if result.parsed_json is not None:
            import json

            previous_output = json.dumps(result.parsed_json, ensure_ascii=False, indent=2)
        schema = read_text(ROOT_DIR / "schemas" / schema_filename)
        return (
            user_prompt
            + "\n\nThe previous output was invalid or failed local JSON schema validation.\n"
            + "Return one corrected JSON object only. No Markdown fences or explanation.\n\n"
            + f"EXPECTED JSON SCHEMA ({schema_filename}):\n"
            + schema
            + "\n\nPREVIOUS OUTPUT:\n"
            + previous_output
        )
