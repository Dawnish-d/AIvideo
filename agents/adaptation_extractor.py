from __future__ import annotations

from typing import Any

from agents.base_agent import AgentExecutionError, BaseAgent, SchemaValidationError
from config import ROOT_DIR
from llm_client import LLMResult
from storage.file_store import append_validation_log, read_text, write_json


class AdaptationExtractorAgent(BaseAgent):
    agent_name = "AdaptationExtractorAgent"
    stage_id = "adaptation"
    role = "改编数据提取者"
    responsibility = "从终稿提取场景表和资产需求表。"
    forbidden_actions = ["新增小说剧情", "把所有资产混在一个列表", "调用两次 LLM"]
    prompt_filename = "adaptation_prompt.md"
    input_files = [
        "story_bible.json",
        "characters/character_001.json",
        "outlines/chapter_001_outline.json",
        "chapters/chapter_001/final.md",
    ]
    output_files = [
        "chapters/chapter_001/adaptation_scene.json",
        "adaptation/asset_requirements.json",
    ]
    expect_json = True
    schema_filename = None

    def _schema_retry_context(self) -> str:
        schema_names = ["adaptation_scene_schema.json", "asset_requirement_schema.json"]
        chunks = []
        for schema_name in schema_names:
            schema_path = ROOT_DIR / "schemas" / schema_name
            chunks.append(f"Schema file: {schema_name}\n{read_text(schema_path)}")
        return "\n\n".join(chunks)

    def validate_output(self, result: LLMResult) -> dict[str, Any]:
        if not result.parse_success or result.parsed_json is None:
            for file_path, schema_name in [
                ("chapters/chapter_001/adaptation_scene.json", "adaptation_scene_schema.json"),
                ("adaptation/asset_requirements.json", "asset_requirement_schema.json"),
            ]:
                append_validation_log(
                    self.project_dir,
                    self.run_id,
                    self.stage_id,
                    file_path,
                    schema_name,
                    False,
                    [result.error or "Adaptation output is not valid JSON."],
                )
            raise AgentExecutionError(result.error or "Adaptation output is not valid JSON.")
        data = result.parsed_json
        if "adaptation_scene" not in data or "asset_requirements" not in data:
            errors = ["Adaptation output must include adaptation_scene and asset_requirements."]
            raise SchemaValidationError(errors[0], errors, self._schema_retry_context())

        schema_pairs = [
            ("adaptation_scene", "chapters/chapter_001/adaptation_scene.json", "adaptation_scene_schema.json"),
            ("asset_requirements", "adaptation/asset_requirements.json", "asset_requirement_schema.json"),
        ]
        all_errors: list[str] = []
        try:
            for key, file_path, schema_name in schema_pairs:
                self.schema_filename = schema_name
                value = data.get(key)
                if not isinstance(value, dict):
                    errors = [f"{key} must be a JSON object."]
                else:
                    errors = self._schema_errors(value)
                append_validation_log(
                    self.project_dir,
                    self.run_id,
                    self.stage_id,
                    file_path,
                    schema_name,
                    not errors,
                    errors,
                )
                all_errors.extend(f"{key}: {error}" for error in errors)
        finally:
            self.schema_filename = None
        if all_errors:
            raise SchemaValidationError("; ".join(all_errors), all_errors, self._schema_retry_context())
        return data

    def save_output(self, validated_output: dict[str, Any]) -> None:
        write_json(self.project_dir / "chapters/chapter_001/adaptation_scene.json", validated_output["adaptation_scene"])
        write_json(self.project_dir / "adaptation/asset_requirements.json", validated_output["asset_requirements"])
