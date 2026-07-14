from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from config import REQUIRED_PROJECT_FILES
from storage.file_store import ensure_dir, read_json, read_text, utc_now, write_text


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            items.append({"parse_error": line})
    return items


def diagnose_project(project_dir: str | Path, partial_reason: str | None = None) -> dict[str, Any]:
    root = Path(project_dir)
    ensure_dir(root / "debug")
    manifest_path = root / "run_manifest.json"
    generation_log_path = root / "logs" / "generation_log.jsonl"
    validation_log_path = root / "logs" / "validation_log.jsonl"

    manifest = read_json(manifest_path) if manifest_path.exists() else {}
    generation_log = _read_jsonl(generation_log_path)
    validation_log = _read_jsonl(validation_log_path)
    missing_required = [
        rel for rel in REQUIRED_PROJECT_FILES
        if rel != "debug/diagnostic_report.md" and not (root / rel).exists()
    ]
    missing_diagnostic_inputs = [
        str(path.relative_to(root)) for path in [manifest_path, generation_log_path, validation_log_path] if not path.exists()
    ]

    failed_stages = [
        item for item in manifest.get("stages", []) if item.get("status") == "failed"
    ]
    stopped_stages = [
        item for item in manifest.get("stages", []) if item.get("status") == "stopped"
    ]
    failed_log_events = [item for item in generation_log if item.get("status") == "failed"]
    validation_failures = [item for item in validation_log if item.get("valid") is False]

    status = manifest.get("status") or "unknown"
    if partial_reason:
        conclusion = f"流程被主动停止：{partial_reason}"
    elif failed_stages:
        first = failed_stages[0]
        conclusion = f"失败阶段：{first.get('stage')} / {first.get('agent')}。"
    elif stopped_stages:
        first = stopped_stages[0]
        conclusion = f"流程已停止在：{first.get('stage')}。"
    elif status == "completed" and not missing_required and not validation_failures:
        conclusion = "流程完成，必需文件和校验日志未发现阻断问题。"
    elif missing_required:
        conclusion = "项目不完整，存在缺失输出文件。"
    else:
        conclusion = "未发现明确失败阶段，请检查日志。"

    report_lines = [
        "# Diagnostic Report",
        "",
        f"- generated_at: {utc_now()}",
        f"- project_dir: {root}",
        f"- manifest_status: {status}",
        f"- conclusion: {conclusion}",
        "",
        "## Missing Diagnostic Inputs",
        "",
        *(f"- {item}" for item in missing_diagnostic_inputs),
        "" if missing_diagnostic_inputs else "- none",
        "",
        "## Missing Required Files",
        "",
        *(f"- {item}" for item in missing_required),
        "" if missing_required else "- none",
        "",
        "## Failed Stages",
        "",
    ]
    if failed_stages:
        for item in failed_stages:
            report_lines.append(f"- {item.get('stage')} / {item.get('agent')}: {item.get('error')}")
    elif failed_log_events:
        for item in failed_log_events:
            report_lines.append(f"- {item.get('stage')} / {item.get('agent')}: {item.get('error')}")
    else:
        report_lines.append("- none")

    report_lines.extend(["", "## Validation Failures", ""])
    if validation_failures:
        for item in validation_failures:
            report_lines.append(f"- {item.get('file')}: {item.get('errors')}")
    else:
        report_lines.append("- none")

    report_lines.extend(["", "## Next Step", ""])
    if partial_reason:
        report_lines.append("继续执行时可使用 --resume-from 指定下一个阶段。")
    elif failed_stages:
        report_lines.append("优先查看 logs/error_report.md 和 debug/failed_raw_outputs/ 中对应阶段的原始输出。")
    elif missing_required:
        report_lines.append("重新运行 python main.py --mock，或从缺失文件对应阶段使用 --resume-from 调试。")
    else:
        report_lines.append("如需复查，可运行 python -m tools.validate_project projects/novel_001。")

    report = "\n".join(report_lines).rstrip() + "\n"
    write_text(root / "debug" / "diagnostic_report.md", report)
    return {
        "project_dir": str(root),
        "status": status,
        "conclusion": conclusion,
        "missing_required_files": missing_required,
        "missing_diagnostic_inputs": missing_diagnostic_inputs,
        "report_path": str(root / "debug" / "diagnostic_report.md"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose an AI novel project directory.")
    parser.add_argument("project_dir", help="Path to projects/novel_001")
    args = parser.parse_args(argv)
    result = diagnose_project(args.project_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
