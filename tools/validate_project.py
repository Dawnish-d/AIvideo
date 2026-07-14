from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from config import (
    JSON_SCHEMA_MAP,
    REQUIRED_PROJECT_FILES,
    ROOT_DIR,
    VIDEO_MVP_JSON_SCHEMA_MAP,
    VIDEO_MVP_REQUIRED_FILES,
)
from storage.file_store import append_validation_log, read_json

try:
    from jsonschema import Draft202012Validator
except Exception:  # pragma: no cover
    Draft202012Validator = None


def validate_with_schema(data: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    if Draft202012Validator is None:
        return [f"Missing required field: {field}" for field in schema.get("required", []) if field not in data]
    validator = Draft202012Validator(schema)
    return [f"{list(error.path)}: {error.message}" for error in sorted(validator.iter_errors(data), key=str)]


def validate_project(
    project_dir: str | Path,
    run_id: str = "",
    write_log: bool = True,
    require_diagnostic: bool = True,
) -> dict[str, Any]:
    root = Path(project_dir)
    result: dict[str, Any] = {
        "project_dir": str(root),
        "valid": True,
        "missing_files": [],
        "json_errors": [],
        "schema_errors": [],
        "manifest_errors": [],
    }
    if not root.exists():
        result["valid"] = False
        result["missing_files"].append(str(root))
        return result

    required_files = list(REQUIRED_PROJECT_FILES)
    if not require_diagnostic and "debug/diagnostic_report.md" in required_files:
        required_files.remove("debug/diagnostic_report.md")

    for rel_path in required_files:
        if not (root / rel_path).exists():
            result["missing_files"].append(rel_path)

    if (root / "video_mvp").exists():
        for rel_path in VIDEO_MVP_REQUIRED_FILES:
            if not (root / rel_path).exists():
                result["missing_files"].append(rel_path)

    manifest_path = root / "run_manifest.json"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest_status = manifest.get("status")
            result["manifest_status"] = manifest_status
            if manifest_status in {"failed", "stopped"}:
                result["manifest_errors"].append(f"run_manifest status is {manifest_status}.")
        except Exception as exc:
            result["json_errors"].append(
                {"file": "run_manifest.json", "error": f"{type(exc).__name__}: {exc}"}
            )

    schema_map = dict(JSON_SCHEMA_MAP)
    if (root / "video_mvp").exists():
        schema_map.update(VIDEO_MVP_JSON_SCHEMA_MAP)

    for rel_path, schema_name in schema_map.items():
        file_path = root / rel_path
        schema_path = ROOT_DIR / "schemas" / schema_name
        if not file_path.exists():
            continue
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except Exception as exc:
            result["json_errors"].append({"file": rel_path, "error": f"{type(exc).__name__}: {exc}"})
            if write_log:
                append_validation_log(root, run_id, "validate", rel_path, schema_name, False, [str(exc)])
            continue
        try:
            schema = read_json(schema_path)
            errors = validate_with_schema(data, schema)
        except Exception as exc:
            errors = [f"Schema validation failed: {type(exc).__name__}: {exc}"]
        if errors:
            result["schema_errors"].append({"file": rel_path, "schema": schema_name, "errors": errors})
        if write_log:
            append_validation_log(root, run_id, "validate", rel_path, schema_name, not errors, errors)

    result["valid"] = (
        not result["missing_files"]
        and not result["json_errors"]
        and not result["schema_errors"]
        and not result["manifest_errors"]
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate an AI novel project directory.")
    parser.add_argument("project_dir", help="Path to projects/novel_001")
    args = parser.parse_args(argv)
    result = validate_project(args.project_dir, write_log=False)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
