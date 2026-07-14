from agents.base_agent import BaseAgent


class ReviewerAgent(BaseAgent):
    agent_name = "ReviewerAgent"
    stage_id = "reviewer"
    role = "第一章审稿者"
    responsibility = "审查草稿并输出结构化 review_v1.json。"
    forbidden_actions = ["直接修改正文", "只输出泛泛好评", "输出 Markdown 解释"]
    prompt_filename = "reviewer_prompt.md"
    input_files = [
        "story_bible.json",
        "characters/character_001.json",
        "outlines/chapter_001_outline.json",
        "chapters/chapter_001/draft_v1.md",
    ]
    output_files = ["chapters/chapter_001/review_v1.json"]
    expect_json = True
    schema_filename = "review_report_schema.json"

