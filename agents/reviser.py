from agents.base_agent import BaseAgent


class ReviserAgent(BaseAgent):
    agent_name = "ReviserAgent"
    stage_id = "reviser"
    role = "第一章修改者"
    responsibility = "根据审稿意见修改草稿，生成 final.md。"
    forbidden_actions = ["推翻原大纲", "改掉故事圣经设定", "输出解释"]
    prompt_filename = "reviser_prompt.md"
    input_files = [
        "story_bible.json",
        "characters/character_001.json",
        "outlines/chapter_001_outline.json",
        "chapters/chapter_001/draft_v1.md",
        "chapters/chapter_001/review_v1.json",
    ]
    output_files = ["chapters/chapter_001/final.md"]
    expect_json = False
    min_text_chars = 180

