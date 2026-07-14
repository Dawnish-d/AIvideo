from storage.file_store import read_json, read_text, write_json, write_text


def test_file_store_json_round_trip(tmp_path):
    path = tmp_path / "nested" / "data.json"
    write_json(path, {"title": "不要回头", "items": [1, 2]})
    assert read_json(path)["title"] == "不要回头"


def test_file_store_markdown_round_trip(tmp_path):
    path = tmp_path / "chapter.md"
    write_text(path, "# 第一章\n\n正文")
    assert "正文" in read_text(path)

