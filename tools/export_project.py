"""Create a safe, shareable source export for this project."""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path


INCLUDED_DIRECTORIES = {
    "agents",
    "docs",
    "input",
    "prompts",
    "schemas",
    "storage",
    "tests",
    "tools",
    "workflows",
}
INCLUDED_ROOT_FILES = {
    "config.py",
    "llm_client.py",
    "main.py",
    "README.md",
    "requirements.txt",
}
EXCLUDED_DIRECTORY_NAMES = {
    ".local_archive",
    "__pycache__",
    ".pytest_cache",
    "exports",
    "projects",
}
EXCLUDED_FILE_NAMES = {".env", ".env.local", ".DS_Store"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}


def export_project(project_root: str | Path | None = None, output_path: str | Path | None = None) -> Path:
    """Write a ZIP that includes source-only files and never includes runtime data."""
    root = Path(project_root) if project_root is not None else Path(__file__).resolve().parent.parent
    root = root.resolve()
    output = Path(output_path) if output_path is not None else root / "exports" / "ai_novel_system_export.zip"
    output.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(root)
            if _include(relative):
                archive.write(path, relative.as_posix())
    return output


def _include(relative: Path) -> bool:
    parts = relative.parts
    if not parts:
        return False
    if any(part in EXCLUDED_DIRECTORY_NAMES for part in parts[:-1]):
        return False
    filename = relative.name
    if filename in EXCLUDED_FILE_NAMES or filename.startswith(".env."):
        return False
    if relative.suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    return len(parts) == 1 and filename in INCLUDED_ROOT_FILES or parts[0] in INCLUDED_DIRECTORIES


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a safe source-only project ZIP.")
    parser.add_argument("--output", help="Output ZIP path; defaults to exports/ai_novel_system_export.zip.")
    args = parser.parse_args()
    archive = export_project(output_path=args.output)
    print(f"Project export created: {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
