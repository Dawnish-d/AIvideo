from agents.base_agent import BaseAgent


class CharacterBuilderAgent(BaseAgent):
    agent_name = "CharacterBuilderAgent"
    stage_id = "character"
    role = "人物卡构建者"
    responsibility = "根据故事圣经生成主角人物卡。"
    forbidden_actions = ["修改 story_bible.json", "生成正文", "新增脱离故事圣经的核心设定"]
    prompt_filename = "character_prompt.md"
    input_files = ["input/project_input.json", "story_bible.json"]
    output_files = ["characters/character_001.json"]
    expect_json = True
    schema_filename = "character_schema.json"
