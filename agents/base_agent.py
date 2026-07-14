from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from typing import Any

from config import AGENT_STAGE_IDS, ROOT_DIR
from llm_client import LLMResult, call_llm
from storage.file_store import (
    append_error,
    append_generation_log,
    append_validation_log,
    read_json,
    read_text,
    update_manifest_stage,
    utc_now,
    write_json,
    write_text,
)

try:
    from jsonschema import Draft202012Validator
except Exception:  # pragma: no cover - exercised only when dependency is missing
    Draft202012Validator = None


class AgentExecutionError(RuntimeError):
    pass


class SchemaValidationError(AgentExecutionError):
    def __init__(self, message: str, errors: list[str], schema_context: str = "") -> None:
        super().__init__(message)
        self.errors = errors
        self.schema_context = schema_context


class BaseAgent:
    agent_name = "BaseAgent"
    stage_id = ""
    role = ""
    responsibility = ""
    forbidden_actions: list[str] = []
    prompt_filename = ""
    input_files: list[str] = []
    output_files: list[str] = []
    expect_json = False
    schema_filename: str | None = None
    min_text_chars = 80

    def __init__(self, project_dir: str | Path, run_id: str, use_mock: bool = False, debug: bool = False) -> None:
        self.project_dir = Path(project_dir)
        self.run_id = run_id
        self.use_mock = use_mock
        self.debug = debug

    @property
    def prompt_path(self) -> Path:
        return ROOT_DIR / "prompts" / self.prompt_filename

    @property
    def schema_path(self) -> Path | None:
        if not self.schema_filename:
            return None
        return ROOT_DIR / "schemas" / self.schema_filename

    def abs_input_files(self) -> list[Path]:
        return [self.resolve_input_path(path) for path in self.input_files]

    def abs_output_files(self) -> list[Path]:
        return [self.project_dir / path for path in self.output_files]

    def resolve_input_path(self, rel_path: str) -> Path:
        project_path = self.project_dir / rel_path
        if project_path.exists() or rel_path.startswith("projects/"):
            return project_path
        root_path = ROOT_DIR / rel_path
        if root_path.exists():
            return root_path
        return project_path

    def check_inputs(self) -> None:
        missing = [str(path) for path in self.abs_input_files() if not path.exists()]
        if missing:
            raise AgentExecutionError(f"Missing input files for {self.stage_id}: {missing}")

    def build_user_prompt(self) -> str:
        parts = [
            f"stage_id: {self.stage_id}",
            f"agent_name: {self.agent_name}",
            f"role: {self.role}",
            f"responsibility: {self.responsibility}",
            "forbidden_actions:",
            "\n".join(f"- {item}" for item in self.forbidden_actions) or "- none",
            "input_files:",
        ]
        for rel_path in self.input_files:
            path = self.resolve_input_path(rel_path)
            content = read_text(path)
            parts.append(f"\n--- FILE: {rel_path} ---\n{content}\n--- END FILE: {rel_path} ---")
        parts.append("\nReturn only the requested output format.")
        return "\n".join(parts)

    def _schema_errors(self, data: dict[str, Any]) -> list[str]:
        schema_path = self.schema_path
        if not schema_path:
            return []
        schema = read_json(schema_path)
        if Draft202012Validator is None:
            missing = [field for field in schema.get("required", []) if field not in data]
            return [f"Missing required field: {field}" for field in missing]
        validator = Draft202012Validator(schema)
        return [f"{list(error.path)}: {error.message}" for error in sorted(validator.iter_errors(data), key=str)]

    def _schema_retry_context(self) -> str:
        schema_path = self.schema_path
        if not schema_path or not schema_path.exists():
            return self.schema_filename or ""
        return f"Schema file: {self.schema_filename}\n{read_text(schema_path)}"

    def _build_schema_retry_prompt(
        self,
        user_prompt: str,
        result: LLMResult,
        validation_error: SchemaValidationError,
    ) -> str:
        previous_output = result.raw_text
        if result.parsed_json is not None:
            previous_output = json.dumps(result.parsed_json, ensure_ascii=False, indent=2)
        schema_context = validation_error.schema_context or self._schema_retry_context()
        errors = "\n".join(f"- {item}" for item in validation_error.errors)
        return (
            user_prompt
            + "\n\nThe previous output was valid JSON, but it failed local JSON schema validation.\n"
            + "Fix the JSON so it satisfies the schema exactly while preserving the story intent.\n"
            + "Return only one corrected JSON object. Do not include Markdown fences or explanations.\n\n"
            + "SCHEMA VALIDATION ERRORS:\n"
            + errors
            + "\n\nEXPECTED JSON SCHEMA:\n"
            + schema_context
            + "\n\nPREVIOUS JSON OUTPUT:\n"
            + previous_output
        )

    def retry_after_schema_error(
        self,
        system_prompt: str,
        user_prompt: str,
        result: LLMResult,
        validation_error: SchemaValidationError,
    ) -> LLMResult:
        retry_prompt = self._build_schema_retry_prompt(user_prompt, result, validation_error)
        return call_llm(
            self.agent_name,
            self.stage_id,
            system_prompt,
            retry_prompt,
            expect_json=self.expect_json,
            project_dir=str(self.project_dir),
            use_mock=self.use_mock,
        )

    def validate_output(self, result: LLMResult) -> Any:
        if self.expect_json:
            if not result.parse_success or result.parsed_json is None:
                append_validation_log(
                    self.project_dir,
                    self.run_id,
                    self.stage_id,
                    self.output_files[0] if self.output_files else "",
                    self.schema_filename or "",
                    False,
                    [result.error or "LLM output is not valid JSON."],
                )
                raise AgentExecutionError(result.error or "LLM output is not valid JSON.")
            errors = self._schema_errors(result.parsed_json)
            append_validation_log(
                self.project_dir,
                self.run_id,
                self.stage_id,
                self.output_files[0],
                self.schema_filename or "",
                not errors,
                errors,
            )
            if errors:
                raise SchemaValidationError("; ".join(errors), errors, self._schema_retry_context())
            return result.parsed_json

        content = result.content_text.strip()
        if len(content) < self.min_text_chars:
            raise AgentExecutionError(f"Text output too short for {self.stage_id}.")
        return content

    def save_output(self, validated_output: Any) -> None:
        if self.expect_json:
            write_json(self.project_dir / self.output_files[0], validated_output)
        else:
            write_text(self.project_dir / self.output_files[0], str(validated_output).strip() + "\n")

    def record_debug_snapshot(self, result: LLMResult, status: str, error: str | None = None) -> None:
        snapshot = {
            "timestamp": utc_now(),
            "stage": self.stage_id,
            "agent": self.agent_name,
            "status": status,
            "input_files": self.input_files,
            "output_files": self.output_files,
            "raw_text": result.raw_text,
            "content_text": result.content_text,
            "parsed_json": result.parsed_json,
            "parse_success": result.parse_success,
            "error": error or result.error,
        }
        write_json(
            self.project_dir / "debug" / "stage_snapshots" / f"{self.stage_id}_{self.agent_name}.json",
            snapshot,
        )

    def save_failed_raw_output(self, result: LLMResult) -> None:
        write_text(
            self.project_dir / "debug" / "failed_raw_outputs" / f"{self.stage_id}_{self.agent_name}_raw.txt",
            result.raw_text or result.error or "",
        )

    def run(self) -> bool:
        started = time.perf_counter()
        input_paths = [str(path) for path in self.abs_input_files()]
        output_paths = [str(path) for path in self.abs_output_files()]
        overwrite = any(path.exists() for path in self.abs_output_files())
        stage_number = AGENT_STAGE_IDS.index(self.stage_id) + 1 if self.stage_id in AGENT_STAGE_IDS else 0
        stage_prefix = f"[{stage_number}/{len(AGENT_STAGE_IDS)}]" if stage_number else f"[{self.stage_id}]"
        print(f"{stage_prefix} {self.agent_name} started...")
        if self.debug:
            print(f"{stage_prefix} inputs: {', '.join(self.input_files) or 'none'}")
            print(f"{stage_prefix} outputs: {', '.join(self.output_files) or 'none'}")
        update_manifest_stage(
            self.project_dir,
            self.stage_id,
            status="running",
            started_at=utc_now(),
            input_files=input_paths,
            output_files=output_paths,
            error=None,
        )
        append_generation_log(
            self.project_dir,
            self.run_id,
            self.stage_id,
            self.agent_name,
            "started",
            input_paths,
            output_paths,
            overwrite=overwrite,
        )
        result = LLMResult("", "", None, not self.expect_json, None)
        try:
            self.check_inputs()
            system_prompt = read_text(self.prompt_path)
            user_prompt = self.build_user_prompt()
            result = call_llm(
                self.agent_name,
                self.stage_id,
                system_prompt,
                user_prompt,
                expect_json=self.expect_json,
                project_dir=str(self.project_dir),
                use_mock=self.use_mock,
            )
            if result.error:
                raise AgentExecutionError(result.error)
            try:
                validated_output = self.validate_output(result)
            except SchemaValidationError as schema_error:
                if self.use_mock:
                    raise
                retry_result = self.retry_after_schema_error(system_prompt, user_prompt, result, schema_error)
                result = retry_result
                if result.error:
                    raise AgentExecutionError(result.error)
                validated_output = self.validate_output(result)
            self.save_output(validated_output)
            self.record_debug_snapshot(result, "success")
            duration = time.perf_counter() - started
            update_manifest_stage(
                self.project_dir,
                self.stage_id,
                status="success",
                finished_at=utc_now(),
                error=None,
            )
            append_generation_log(
                self.project_dir,
                self.run_id,
                self.stage_id,
                self.agent_name,
                "success",
                input_paths,
                output_paths,
                duration,
                overwrite=overwrite,
            )
            first_output = self.output_files[0] if self.output_files else ""
            print(f"{stage_prefix} {self.agent_name} success: projects/novel_001/{first_output}")
            if self.debug:
                print(
                    f"{stage_prefix} snapshot: "
                    f"projects/novel_001/debug/stage_snapshots/{self.stage_id}_{self.agent_name}.json"
                )
            return True
        except Exception as exc:
            duration = time.perf_counter() - started
            error = f"{type(exc).__name__}: {exc}"
            self.save_failed_raw_output(result)
            self.record_debug_snapshot(result, "failed", error)
            append_error(self.project_dir, f"Stage {self.stage_id} failed.", error + "\n" + traceback.format_exc())
            update_manifest_stage(
                self.project_dir,
                self.stage_id,
                status="failed",
                finished_at=utc_now(),
                error=error,
            )
            append_generation_log(
                self.project_dir,
                self.run_id,
                self.stage_id,
                self.agent_name,
                "failed",
                input_paths,
                output_paths,
                duration,
                error,
                overwrite=overwrite,
            )
            print(f"FAILED at stage: {self.stage_id}")
            print(f"Reason: {error}")
            print("See:")
            print("- projects/novel_001/logs/error_report.md")
            print("- projects/novel_001/debug/failed_raw_outputs/")
            print("- projects/novel_001/debug/diagnostic_report.md")
            return False
