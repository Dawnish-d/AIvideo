from __future__ import annotations

from pathlib import Path

from config import INPUT_PATH
from storage.file_store import write_json


def _ask(prompt: str, default: str) -> str:
    value = input(f"{prompt}（默认：{default}）：").strip()
    return value or default


def _ask_bool(prompt: str, default: bool = True) -> bool:
    default_text = "Y" if default else "N"
    value = input(f"{prompt}（Y/N，默认：{default_text}）：").strip().lower()
    if not value:
        return default
    return value in {"y", "yes", "是", "1", "true"}


def _ask_list(prompt: str, defaults: list[str]) -> list[str]:
    print(f"{prompt}，用分号分隔。")
    print("默认：")
    for item in defaults:
        print(f"- {item}")
    value = input("请输入，直接回车使用默认：").strip()
    if not value:
        return defaults
    return [item.strip() for item in value.replace("；", ";").split(";") if item.strip()]


def setup_project_input(input_path: str | Path = INPUT_PATH) -> Path:
    print("AI 小说 IP 自动孵化系统 - 项目设定向导")
    print("直接回车会使用默认值。")
    print("")

    genre = _ask("题材/类型", "校园悬疑")
    basic_idea = _ask("一句话创意", "男主在宿舍桌前发现一张奇怪纸条，纸条提醒他今晚不要回头。")
    main_character = _ask("主角设定", "普通男大学生")
    style = _ask("风格要求", "紧张、悬疑、画面感强")
    target_reader = _ask("目标读者", "喜欢校园悬疑和反转短篇的年轻读者")
    adaptation_priority = _ask_bool("是否优先考虑后续短视频/漫剧改编", True)
    chapter_count_text = _ask("第一阶段章节数", "1")
    try:
        chapter_count = max(1, int(chapter_count_text))
    except ValueError:
        chapter_count = 1
    forbidden_elements = _ask_list(
        "禁用元素",
        [
            "不要出现过度血腥描写",
            "不要直接模仿具体已出版作品",
            "不要使用真实学校名称",
        ],
    )

    data = {
        "mode": "user_guided",
        "genre": genre,
        "basic_idea": basic_idea,
        "main_character": main_character,
        "style": style,
        "target_reader": target_reader,
        "adaptation_priority": adaptation_priority,
        "chapter_count": chapter_count,
        "forbidden_elements": forbidden_elements,
    }
    output_path = write_json(input_path, data)
    print(f"已保存输入设定：{output_path}")
    return output_path

