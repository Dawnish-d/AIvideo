from agents.base_agent import BaseAgent


class OutlinePlannerAgent(BaseAgent):
    agent_name = "OutlinePlannerAgent"
    stage_id = "outline"
    role = "第一章大纲规划者"
    responsibility = "根据故事圣经和人物卡生成第一章大纲与场景计划。"
    forbidden_actions = ["修改故事圣经", "修改人物卡", "生成完整正文"]
    prompt_filename = "outline_prompt.md"
    input_files = ["story_bible.json", "characters/character_001.json"]
    output_files = ["outlines/chapter_001_outline.json"]
    expect_json = True
    schema_filename = "chapter_outline_schema.json"

