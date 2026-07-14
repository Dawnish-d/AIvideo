from __future__ import annotations

from pathlib import Path


def load_env_values(path: str | Path) -> dict[str, str]:
    env_path = Path(path)
    if not env_path.exists():
        return {}
    values: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def write_env_values(path: str | Path, updates: dict[str, str | None]) -> None:
    env_path = Path(path)
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    handled: set[str] = set()
    output: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            output.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key not in updates:
            output.append(line)
            continue
        handled.add(key)
        value = updates[key]
        if value is not None:
            output.append(f"{key}={_clean_env_value(value)}")

    for key, value in updates.items():
        if key in handled or value is None:
            continue
        output.append(f"{key}={_clean_env_value(value)}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(output).rstrip() + ("\n" if output else ""), encoding="utf-8")


def mask_api_key(api_key: str) -> str:
    cleaned = str(api_key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) < 12:
        return "已配置"
    return f"{cleaned[:3]}...{cleaned[-4:]}"


def _clean_env_value(value: str) -> str:
    cleaned = str(value).strip()
    if "\n" in cleaned or "\r" in cleaned:
        raise ValueError("环境变量值不能包含换行。")
    return cleaned
