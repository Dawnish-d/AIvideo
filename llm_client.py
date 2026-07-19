from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config import DEFAULT_MODEL, get_api_mode, get_model_name, get_openai_base_url
from storage.file_store import append_jsonl, load_manifest, utc_now


@dataclass
class LLMResult:
    raw_text: str
    content_text: str
    parsed_json: dict[str, Any] | None
    parse_success: bool
    error: str | None = None


def strip_markdown_code_fence(text: str) -> str:
    stripped = text.strip()
    match = re.fullmatch(r"```(?:json|markdown|md|text)?\s*(.*?)\s*```", stripped, re.DOTALL)
    if match:
        return match.group(1).strip()
    return stripped


def extract_json_candidate(text: str) -> str:
    stripped = strip_markdown_code_fence(text)
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def repair_json_text(text: str) -> str:
    candidate = extract_json_candidate(text)
    candidate = candidate.replace("\ufeff", "").strip()
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    return _balance_json_delimiters(candidate)


def _balance_json_delimiters(text: str) -> str:
    output: list[str] = []
    stack: list[str] = []
    in_string = False
    escaped = False
    matching = {"}": "{", "]": "["}
    closing = {"{": "}", "[": "]"}
    for char in text:
        if in_string:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            output.append(char)
            continue
        if char in closing:
            stack.append(char)
            output.append(char)
            continue
        if char in matching:
            expected = matching[char]
            while stack and stack[-1] != expected:
                output.append(closing[stack.pop()])
            if stack and stack[-1] == expected:
                stack.pop()
                output.append(char)
            continue
        output.append(char)
    while stack:
        output.append(closing[stack.pop()])
    return "".join(output)


def parse_json_text(text: str) -> tuple[dict[str, Any] | None, str | None, str]:
    candidate = extract_json_candidate(text)
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed, None, candidate
        return None, "Top-level JSON value is not an object.", candidate
    except json.JSONDecodeError as first_error:
        repaired = repair_json_text(candidate)
        try:
            parsed = json.loads(repaired)
            if isinstance(parsed, dict):
                return parsed, None, repaired
            return None, "Top-level JSON value is not an object.", repaired
        except json.JSONDecodeError as second_error:
            return None, f"{first_error}; repair failed: {second_error}", repaired


def _current_run_id(project_dir: str | Path | None) -> str:
    if not project_dir:
        return ""
    manifest = load_manifest(project_dir)
    return str(manifest.get("run_id", ""))


def _log_prompt(
    project_dir: str | Path | None,
    run_id: str,
    agent_name: str,
    stage_id: str,
    system_prompt: str,
    user_prompt: str,
    expect_json: bool,
) -> None:
    if not project_dir:
        return
    append_jsonl(
        Path(project_dir) / "logs" / "prompt_history.jsonl",
        {
            "timestamp": utc_now(),
            "run_id": run_id,
            "agent": agent_name,
            "stage": stage_id,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
            "expect_json": expect_json,
            "prompt_char_count": len(system_prompt) + len(user_prompt),
        },
    )


def _log_raw_response(
    project_dir: str | Path | None,
    run_id: str,
    agent_name: str,
    stage_id: str,
    raw_text: str,
    parse_success: bool,
    error: str | None,
) -> None:
    if not project_dir:
        return
    append_jsonl(
        Path(project_dir) / "logs" / "llm_raw_responses.jsonl",
        {
            "timestamp": utc_now(),
            "run_id": run_id,
            "agent": agent_name,
            "stage": stage_id,
            "raw_response": raw_text,
            "parse_success": parse_success,
            "error": error,
        },
    )


def _redact_api_key(text: str | None) -> str | None:
    api_key = os.environ.get("OPENAI_API_KEY")
    if text and api_key:
        return text.replace(api_key, "[REDACTED_OPENAI_API_KEY]")
    return text


def call_llm(
    agent_name: str,
    stage_id: str,
    system_prompt: str,
    user_prompt: str,
    expect_json: bool = False,
    project_dir: str | None = None,
    use_mock: bool = False,
) -> LLMResult:
    run_id = _current_run_id(project_dir)
    _log_prompt(project_dir, run_id, agent_name, stage_id, system_prompt, user_prompt, expect_json)
    if use_mock:
        raw_text = mock_response(stage_id, user_prompt)
        parsed_json = None
        content_text = raw_text.strip()
        parse_success = not expect_json
        error = None
        if expect_json:
            parsed_json, error, content_text = parse_json_text(raw_text)
            parse_success = parsed_json is not None
        result = LLMResult(raw_text, content_text, parsed_json, parse_success, error)
        _log_raw_response(project_dir, run_id, agent_name, stage_id, raw_text, parse_success, error)
        return result

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        error = "OPENAI_API_KEY is not set. Use --mock or configure the environment variable."
        result = LLMResult("", "", None, False if expect_json else True, error)
        _log_raw_response(project_dir, run_id, agent_name, stage_id, "", result.parse_success, error)
        return result

    try:
        from openai import OpenAI

        base_url = get_openai_base_url()
        client = OpenAI(api_key=api_key, base_url=base_url) if base_url else OpenAI(api_key=api_key)
        raw_text = _call_openai_once(client, system_prompt, user_prompt)
        content_text = strip_markdown_code_fence(raw_text)
        parsed_json = None
        parse_success = not expect_json
        error = None
        if expect_json:
            parsed_json, error, content_text = parse_json_text(raw_text)
            parse_success = parsed_json is not None
            if not parse_success:
                _log_raw_response(project_dir, run_id, agent_name, stage_id, raw_text, False, error)
                retry_prompt = (
                    user_prompt
                    + "\n\n上一次输出不是合法 JSON。请根据原始任务重新输出一次，只输出合法 JSON，"
                    "不要输出 Markdown、解释或代码块。上一次原始输出如下：\n"
                    + raw_text
                )
                _log_prompt(project_dir, run_id, agent_name, stage_id, system_prompt, retry_prompt, expect_json)
                retry_raw_text = _call_openai_once(client, system_prompt, retry_prompt)
                retry_parsed_json, retry_error, retry_content_text = parse_json_text(retry_raw_text)
                _log_raw_response(
                    project_dir,
                    run_id,
                    agent_name,
                    stage_id,
                    retry_raw_text,
                    retry_parsed_json is not None,
                    retry_error,
                )
                raw_text = retry_raw_text
                content_text = retry_content_text
                parsed_json = retry_parsed_json
                parse_success = retry_parsed_json is not None
                error = retry_error
        result = LLMResult(raw_text, content_text, parsed_json, parse_success, error)
        if not expect_json or parse_success:
            _log_raw_response(project_dir, run_id, agent_name, stage_id, raw_text, parse_success, error)
        return result
    except Exception as exc:
        error = _redact_api_key(f"{type(exc).__name__}: {exc}")
        result = LLMResult("", "", None, False if expect_json else True, error)
        _log_raw_response(project_dir, run_id, agent_name, stage_id, "", result.parse_success, error)
        return result


def _call_openai_once(client: Any, system_prompt: str, user_prompt: str) -> str:
    mode = get_api_mode()
    if mode == "chat_completions" or (mode == "auto" and get_openai_base_url()):
        return _call_openai_chat_completions(client, system_prompt, user_prompt)
    if mode in {"responses", "auto"}:
        return _call_openai_responses(client, system_prompt, user_prompt)
    raise ValueError(f"Unsupported OPENAI_API_MODE: {mode}")


def _call_openai_responses(client: Any, system_prompt: str, user_prompt: str) -> str:
    response = client.responses.create(
        model=get_model_name() or DEFAULT_MODEL,
        instructions=system_prompt,
        input=user_prompt,
        store=False,
    )
    return getattr(response, "output_text", None) or str(response)


def _call_openai_chat_completions(client: Any, system_prompt: str, user_prompt: str) -> str:
    response = client.chat.completions.create(
        model=get_model_name() or DEFAULT_MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError):
        content = None
    return content or str(response)


def _extract_file_content(user_prompt: str, rel_path: str) -> str:
    pattern = rf"--- FILE: {re.escape(rel_path)} ---\n(.*?)\n--- END FILE: {re.escape(rel_path)} ---"
    match = re.search(pattern, user_prompt, re.DOTALL)
    return match.group(1).strip() if match else ""


def _extract_file_json(user_prompt: str, rel_path: str) -> dict[str, Any]:
    content = _extract_file_content(user_prompt, rel_path)
    if not content:
        return {}
    try:
        data = json.loads(content)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _project_seed(user_prompt: str) -> dict[str, Any]:
    config = _extract_file_json(user_prompt, "project_config.json")
    if not config:
        config = _extract_file_json(user_prompt, "input/project_input.json")
    return {
        "project_id": config.get("project_id", "novel_001"),
        "genre": config.get("genre", "校园悬疑"),
        "basic_idea": config.get("basic_idea", "男主在宿舍桌前发现一张奇怪纸条，纸条提醒他今晚不要回头。"),
        "main_character": config.get("main_character", "普通男大学生"),
        "style": config.get("style", "紧张、悬疑、画面感强"),
        "target_reader": config.get("target_reader", "喜欢校园悬疑和反转短篇的年轻读者"),
        "forbidden_elements": config.get(
            "forbidden_elements",
            ["不要出现过度血腥描写", "不要直接模仿具体已出版作品", "不要使用真实学校名称"],
        ),
    }


def _story_from_prompt(user_prompt: str) -> dict[str, Any]:
    story = _extract_file_json(user_prompt, "story_bible.json")
    if story:
        return story
    return mock_story_bible(_project_seed(user_prompt))


def _character_from_prompt(user_prompt: str) -> dict[str, Any]:
    character = _extract_file_json(user_prompt, "characters/character_001.json")
    if character:
        return character
    return mock_character(_story_from_prompt(user_prompt))


def mock_story_bible(seed: dict[str, Any]) -> dict[str, Any]:
    title = "不要回头"
    idea = str(seed["basic_idea"])
    if "纸条" not in idea and idea:
        title = idea[:12].strip("，。,. ") or title
    return {
        "project_id": seed["project_id"],
        "title": title,
        "logline": f"{seed['main_character']}遭遇异常警告，必须在恐惧中确认真相。",
        "genre": [seed["genre"]],
        "theme": "好奇心、恐惧与自我保护的代价",
        "tone": seed["style"],
        "target_reader": seed["target_reader"],
        "world_type": "现代虚构校园",
        "core_hook": seed["basic_idea"],
        "main_conflict": "主角想确认真相，但越接近答案越危险。",
        "ending_direction": "第一章以强悬念收束，为后续章节留下异常来源与人物隐瞒。",
        "protagonist_arc": "从理性怀疑到被迫承认异常存在。",
        "main_characters": ["character_001"],
        "forbidden_elements": seed["forbidden_elements"],
        "adaptation_notes": {
            "adaptation_priority": True,
            "preferred_scene_count_per_chapter": 3,
            "preferred_character_count_per_scene": 1,
            "visual_style": seed["style"],
        },
        "core_concept": f"{seed['basic_idea']} 主角身份设定为：{seed['main_character']}。故事以{seed['style']}为主要表达方向，面向{seed['target_reader']}。",
        "world_rules": [
            "故事发生在虚构场景中，不使用真实学校或真实机构名称。",
            "悬疑来自环境、线索和人物选择，不依赖过度血腥描写。",
            "所有关键线索都要能服务后续短视频或漫剧改编。",
        ],
        "themes": ["好奇心与恐惧", "自我保护", "隐藏真相"],
        "chapters": [
            {
                "chapter_id": "chapter_001",
                "title": title,
                "goal": "建立核心异常事件、主角目标和第一章结尾钩子。",
            }
        ],
    }


def mock_character(story: dict[str, Any]) -> dict[str, Any]:
    return {
        "character_id": "character_001",
        "name": "林舟",
        "role": "protagonist",
        "age": 20,
        "identity": "普通男大学生",
        "appearance": {
            "gender": "male",
            "body_type": "清瘦普通",
            "hair": "黑色短发",
            "clothing_style": "深色外套、普通运动鞋",
        },
        "personality": {
            "surface": "冷静克制，不愿轻易表现恐惧。",
            "inner": "敏感且好奇，遇到异常会反复寻找逻辑解释。",
            "weakness": "过度相信自己的判断，容易为了确认真相冒险。",
            "strength": "观察细节能力强，能在压力下保留行动能力。",
        },
        "goal": f"弄清《{story.get('title', '不要回头')}》事件背后的真相。",
        "fear": "害怕自己已经被未知存在盯上，也害怕身边人早已知道真相却选择沉默。",
        "secret": "曾经遇到过类似异常，但一直没有告诉身边人。",
        "relationship": {
            "character_002": "室友或同伴，表面轻松但回避核心线索。",
        },
        "voice_style": "短句偏多，紧张时会压低声音追问细节。",
        "visual_adaptation": {
            "asset_priority": "high",
            "required_expressions": ["疑惑", "警觉", "压抑", "恐惧"],
            "required_poses": ["低头看纸条", "贴门倾听", "按住书本", "僵住不回头"],
        },
        "background": "普通年轻人，性格谨慎，习惯用理性解释异常。",
        "motivation": f"弄清《{story.get('title', '不要回头')}》事件背后的真相，同时保护自己不被卷入未知危险。",
        "secrets": ["曾经遇到过类似异常，但一直没有告诉身边人。"],
        "visual_notes": "普通年轻男性，动作细节偏谨慎，适合悬疑短视频镜头表现。",
        "relationships": [
            {"character_id": "character_002", "name": "许辰", "relation": "室友或同伴，表面轻松但回避核心线索"}
        ],
    }


def mock_response(stage_id: str, user_prompt: str = "") -> str:
    seed = _project_seed(user_prompt)
    story = _story_from_prompt(user_prompt)
    character = _character_from_prompt(user_prompt)
    chapter_title = story.get("chapters", [{}])[0].get("title", story.get("title", "纸条"))
    responses = {
        "story_bible": mock_story_bible(seed),
        "character": mock_character(story),
        "outline": {
            "chapter_id": "chapter_001",
            "title": chapter_title,
            "position": 1,
            "chapter_goal": "让主角遭遇核心异常事件，并意识到自己必须在确认真相和保护自身之间选择。",
            "summary": f"{character.get('name', '林舟')}遭遇事件：{story.get('core_concept', seed['basic_idea'])} 他试图验证线索，却发现身边人都在回避。结尾出现反常声音或视觉钩子。",
            "main_scene": "深夜宿舍与走廊",
            "characters": ["character_001", "character_002"],
            "conflict": "林舟想确认真相，但所有线索都在逼他遵守纸条警告。",
            "emotional_curve": ["困惑", "不安", "怀疑", "恐惧", "被迫选择"],
            "hook_start": "桌上突然出现匿名纸条。",
            "hook_end": "林舟身后响起和自己一模一样的声音。",
            "foreshadowing": ["纸条折痕", "走廊灯闪三次", "室友提前收起镜子"],
            "word_count_target": 2500,
            "adaptation_value": 8,
            "scene_plan": [
                {
                    "scene_id": "chapter_001_scene_001",
                    "scene_title": "桌上的纸条",
                    "location": "宿舍",
                    "time": "夜晚",
                    "characters": ["character_001"],
                    "props": ["纸条", "台灯", "书包"],
                    "scene_goal": "引出警告。",
                    "actions": ["林舟开灯", "发现纸条", "确认门窗"],
                    "emotion_curve": ["疲惫", "疑惑", "警觉"],
                    "visual_notes": "桌面局部特写，纸条字迹清晰。",
                },
                {
                    "scene_id": "chapter_001_scene_002",
                    "scene_title": "室友的回避",
                    "location": "宿舍",
                    "time": "夜晚",
                    "characters": ["character_001", "character_002"],
                    "props": ["手机", "镜子"],
                    "scene_goal": "让林舟发现室友反常。",
                    "actions": ["询问室友", "室友否认", "室友藏起镜子"],
                    "emotion_curve": ["试探", "怀疑", "压抑"],
                    "visual_notes": "室友说话时避开林舟视线。",
                },
                {
                    "scene_id": "chapter_001_scene_003",
                    "scene_title": "不要回头",
                    "location": "宿舍走廊",
                    "time": "午夜",
                    "characters": ["character_001"],
                    "props": ["门缝", "走廊灯"],
                    "scene_goal": "完成章节钩子。",
                    "actions": ["灯光闪烁", "脚步声停在身后", "林舟听见自己的声音"],
                    "emotion_curve": ["紧张", "恐惧", "僵住"],
                    "visual_notes": "背后留白，不直接展示来源。",
                },
            ],
        },
        "reviewer": {
            "chapter_id": "chapter_001",
            "version": "draft_v1",
            "overall_score": 80,
            "scores": {
                "plot_logic": 8,
                "character_consistency": 8,
                "style_consistency": 8,
                "tension": 8,
                "readability": 8,
                "adaptation_value": 9,
                "originality_risk": 8,
            },
            "problems": [
                {
                    "type": "pacing",
                    "severity": "medium",
                    "location": "middle",
                    "problem": "中段询问室友的压迫感还可以更强。",
                    "suggestion": "增加室友藏起镜子和走廊灯闪烁的动作细节。",
                }
            ],
            "revision_instruction": "保留核心剧情，增强中段动作细节和结尾钩子的压迫感。",
        },
        "adaptation": {
            "adaptation_scene": {
                "chapter_id": "chapter_001",
                "adaptation_scenes": [
                    {
                        "scene_id": "C001_S001",
                        "duration_estimate": "45s",
                        "location": "宿舍桌前",
                        "characters": ["林舟"],
                        "action": "林舟发现纸条并检查宿舍门窗。",
                        "emotion": "疑惑转为警觉",
                        "dialogue": "今晚不要回头？谁放的？",
                        "camera": "纸条特写后切到林舟缓慢抬头。",
                        "assets": ["纸条", "台灯", "书桌", "宿舍门"],
                    },
                    {
                        "scene_id": "C001_S002",
                        "duration_estimate": "60s",
                        "location": "宿舍",
                        "characters": ["林舟", "许辰"],
                        "action": "林舟追问室友，室友否认并悄悄收起镜子。",
                        "emotion": "怀疑、压抑",
                        "dialogue": "我回来之前，有人进来过吗？",
                        "camera": "双人中景，镜子从画面边缘被拿走。",
                        "assets": ["镜子", "手机", "床铺"],
                    },
                    {
                        "scene_id": "C001_S003",
                        "duration_estimate": "50s",
                        "location": "宿舍走廊",
                        "characters": ["林舟"],
                        "action": "走廊灯闪烁，身后响起林舟自己的声音。",
                        "emotion": "恐惧、僵住",
                        "dialogue": "别回头。",
                        "camera": "背后留白，固定镜头压迫。",
                        "assets": ["走廊灯", "门缝", "阴影"],
                    },
                ],
            },
            "asset_requirements": {
                "chapter_id": "chapter_001",
                "required_assets": {
                    "characters": [
                        {
                            "character_id": "character_001",
                            "poses": ["站立僵住", "低头看纸条", "侧耳倾听"],
                            "expressions": ["疑惑", "警觉", "恐惧"],
                            "priority": "high",
                        },
                        {
                            "character_id": "character_002",
                            "poses": ["坐在床边", "收起镜子"],
                            "expressions": ["回避", "紧张"],
                            "priority": "medium",
                        },
                    ],
                    "scenes": [
                        {"scene_id": "dorm_room_night", "description": "夜晚大学宿舍，台灯冷光", "priority": "high"},
                        {"scene_id": "dorm_corridor_midnight", "description": "午夜宿舍走廊，灯光闪烁", "priority": "high"},
                    ],
                    "props": [
                        {"prop_id": "warning_note", "description": "写着今晚不要回头的纸条", "priority": "high"},
                        {"prop_id": "small_mirror", "description": "被室友藏起的小镜子", "priority": "medium"},
                    ],
                    "audio": [
                        {"type": "foley", "description": "走廊远处脚步声", "priority": "high"},
                        {"type": "voice", "description": "与主角相似的低声警告", "priority": "high"},
                    ],
                },
            },
        },
    }
    if stage_id == "chapter_writer":
        return _mock_chapter_text(chapter_title, seed, revised=False)
    if stage_id == "reviser":
        return _mock_chapter_text(chapter_title, seed, revised=True)
    if stage_id in responses:
        return json.dumps(responses[stage_id], ensure_ascii=False, indent=2)
    return ""


def _mock_chapter_text(chapter_title: str, seed: dict[str, Any], revised: bool) -> str:
    title = f"# 第一章：{chapter_title}\n\n"
    setup = (
        "林舟推开宿舍门时，楼道里的灯刚好闪了三下。\n\n"
        "第一下，他看见门牌上的数字短暂变暗。第二下，走廊尽头的安全出口灯像被什么遮住。第三下，他的影子在门上慢了半拍，才跟着他一起进屋。\n\n"
        f"他停了停，告诉自己只是太累。这个故事的底色是{seed['style']}。今晚压在他心口的创意很简单：{seed['basic_idea']}\n\n"
        "晚自习拖到十一点半，整栋宿舍楼都被一种压低的安静罩住。林舟换鞋，把书包放到桌边。台灯亮起的瞬间，他看见桌面中央压着一张纸条。纸条被折过两次，边角很齐，正好摆在他每天放水杯的位置。\n\n"
        "纸上只有一行字：今晚不要回头。\n\n"
    )
    investigation = (
        "林舟没有立刻伸手。他先看门锁，再看窗户。窗扣扣得好好的，门锁也没有撬动痕迹。室友许辰的床帘半垂着，里面传出很轻的键盘声，可屏幕光没有照出来。\n\n"
        "“你放的？”林舟问。\n\n"
        "床帘里安静了两秒。许辰探出头，眼神落在纸条上，又很快移开：“什么东西？我刚才一直在打游戏。”\n\n"
        "林舟把纸条翻过来，背面空白。纸很普通，可字迹太用力，最后一笔几乎划破纸面。他把纸条贴近台灯，发现折痕里有一点灰，像是从很久没打开过的柜子里取出来的。\n\n"
        "他想起下午离开宿舍前，桌面上还摊着一本习题册，水杯压在右上角，椅子被他推进桌下。现在习题册合上了，水杯挪到左边，椅子却保持着被拉开的姿势。有人进来过，而且很熟悉他的习惯。\n\n"
        "许辰重新拉上床帘，里面却没有继续响键盘声。林舟站在原地，听见自己手机震了一下。屏幕上没有消息，只有相机界面不知什么时候被打开，前置镜头黑着，像一只没有眨动的眼睛。\n\n"
        "他关掉手机，走到门边。门缝底下的光忽然断开，像有人正站在外面。脚步声从走廊尽头慢慢靠近，停在他们宿舍门口，没有敲门，也没有说话。\n\n"
        "林舟把耳朵贴近门板。外面没有呼吸声，只有很轻的衣料摩擦，像有人正低头看门缝。过了几秒，门外响起钥匙碰撞的声音。一把钥匙插进锁孔，轻轻转了一下，却没有真正拧开。那动作不像要进来，更像在确认里面的人有没有听见。\n\n"
        "他退回桌边，打开宿舍群。最后一条消息停在晚上九点，是楼长提醒十二点后不要在走廊逗留。下面没有人回复。林舟往上翻，才发现这条提醒每天都有，措辞几乎一样，只是今天多了一句：听见有人叫自己名字时，不要应声。\n\n"
        "他把手机递给许辰。许辰只看了一眼就别开脸，像那一行字会烫伤眼睛。林舟心里的疑问被压得更深：如果这不是第一次发生，为什么没人说？如果所有人都知道规矩，为什么只有他收到纸条？\n\n"
        "群公告下面还有一张被撤回的图片，只剩文件名残留在缓存记录里：back_001.jpg。林舟盯着那个名字，背后慢慢起了一层冷汗。back 是背后，也是回头。他忽然觉得纸条上的字不是警告，而是一条已经被很多人验证过的生存规则。\n\n"
        "更奇怪的是，图片发送者显示为林舟自己，可他从未发过这张图。\n\n"
        "“别开。”许辰忽然说。\n\n"
    )
    pressure = (
        "林舟回头看他。许辰已经把桌上的小镜子扣进抽屉，动作快得像怕镜面照见什么。抽屉合上前，林舟看见镜面里并没有照出许辰，只照出自己站在门边的背影。\n\n"
        "“你知道这张纸条。”林舟压低声音。\n\n"
        "许辰的喉结动了一下：“我不知道。我只知道，十二点以前，别看身后。”\n\n"
        "这句话让宿舍里的空气更冷。林舟想笑一下，把它当成室友合伙开的恶作剧，可他笑不出来。墙上的电子钟跳到十一点五十八分，红色数字映在柜门上，像一排低垂的眼睛。\n\n"
        "他逼自己按流程思考：如果是恶作剧，就必须有人能进门；如果是威胁，就必须有人知道他今晚几点回来；如果是许辰参与，那许辰为什么比他还害怕？每一个解释都能成立一半，又在另一半里断掉。\n\n"
        "门外的人终于动了。那脚步没有离开，而是贴着门板慢慢绕了一圈，仿佛门外不是走廊，而是有人沿着一面看不见的墙在房间里走。林舟的手还搭在门把上，掌心全是汗。\n\n"
        "许辰从床上下来，赤脚踩在地上，没有发出一点声音。他把手机屏幕按灭，指了指林舟桌上的纸条，又指了指抽屉里的镜子，嘴唇几乎不动：“把它收起来，别让它看见。”\n\n"
        "“它？”林舟问。\n\n"
        "许辰没有回答。他的目光越过林舟，落在林舟背后的墙上。那面墙上什么都没有，只有一排挂钩和一件深色外套。可许辰的脸色在那一刻彻底白了，像看见外套下面站着一个人。\n\n"
        "林舟没有立刻转身。他盯着许辰的眼睛，试图从里面找到一个正常解释。可许辰的瞳孔里映出的并不是林舟，而是一条更暗的走廊。走廊尽头，有个人背对着他们站着，穿着和林舟一样的外套。\n\n"
    )
    revised_insert = (
        "林舟照做了。他把纸条夹进一本旧教材，刚合上书，书页里却传来很轻的刮擦声，像有人用指甲在纸背后重新写字。他猛地按住封面，手下的震动停了。\n\n"
        "许辰示意他后退。两个人一点点挪到床架旁，谁也不敢碰亮光。黑暗还没有来，宿舍却像提前进入夜里。林舟能听见楼上水管里断续的响声，听见隔壁有人翻身，听见自己的心跳在耳膜上撞。\n\n"
        "他忽然意识到，门外的脚步声并不是从走廊传来的。那声音更近，近得像在宿舍内部，只是隔着一层看不见的薄膜。每走一步，地面都没有震动，只有他的影子轻轻晃一下。\n\n"
        "十二点整，整层楼同时熄灯。黑暗落下来的速度太快，台灯、手机、走廊灯全在同一瞬间失去光。宿舍里只剩两个人的呼吸声，一个急，一个压得很低。\n\n"
        "门缝外传来三下敲门声。\n\n"
        "第一下很轻，像指节试探。第二下更重，床架跟着震了一下。第三下之后，门外传来林舟自己的声音：“我回来了，开门。”\n\n"
        "许辰死死抓住他的手腕，指尖凉得不像活人。林舟盯着门把，听见那个声音又说了一遍，这次更近，像贴着他的耳朵：“林舟，别让他站在你后面。”\n\n"
    )
    ending = (
        "林舟没有开门，也没有回头。\n\n"
        "可背后还是响起一个声音。\n\n"
        "那声音和他自己一模一样，贴着他的后颈说：“林舟，别回头。”\n\n"
        "他的视线落在黑暗中的窗玻璃上。玻璃像一面暗掉的镜子，隐约映出他和许辰的轮廓。可在他们之间，还站着第三个影子。那个影子低着头，肩膀微微起伏，像正在无声地笑。\n\n"
        "林舟终于明白纸条不是提醒他躲开门外的东西。\n\n"
        "纸条提醒的是：别看见已经进来的那个。\n"
    )
    if revised:
        return title + setup + investigation + pressure + revised_insert + ending
    return title + setup + investigation + pressure + ending
