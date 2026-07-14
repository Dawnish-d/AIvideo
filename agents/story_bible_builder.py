from agents.base_agent import BaseAgent


class StoryBibleBuilderAgent(BaseAgent):
    agent_name = "StoryBibleBuilderAgent"
    stage_id = "story_bible"
    role = "故事圣经构建者"
    responsibility = "根据项目配置生成第一阶段唯一真相来源 story_bible.json。"
    forbidden_actions = ["生成正文", "修改用户输入", "模仿具体作者"]
    prompt_filename = "story_bible_prompt.md"
    input_files = ["input/project_input.json"]
    output_files = ["story_bible.json"]
    expect_json = True
    schema_filename = "story_bible_schema.json"
