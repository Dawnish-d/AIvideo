from agents.base_agent import BaseAgent


class ChapterWriterAgent(BaseAgent):
    agent_name = "ChapterWriterAgent"
    stage_id = "chapter_writer"
    role = "第一章草稿写作者"
    responsibility = "根据故事圣经、人物卡和大纲写第一章正文草稿。"
    forbidden_actions = ["改变核心设定", "输出分析说明", "违反 forbidden_elements"]
    prompt_filename = "chapter_writer_prompt.md"
    input_files = ["story_bible.json", "characters/character_001.json", "outlines/chapter_001_outline.json"]
    output_files = ["chapters/chapter_001/draft_v1.md"]
    expect_json = False
    min_text_chars = 180

