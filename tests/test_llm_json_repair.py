from llm_client import parse_json_text


def test_parse_json_repairs_missing_nested_object_closer_before_array_end():
    malformed = '{"beats":[{"id":1,"evidence":{"text":"source"}],"status":"ok"}'

    parsed, error, _ = parse_json_text(malformed)

    assert error is None
    assert parsed == {"beats": [{"id": 1, "evidence": {"text": "source"}}], "status": "ok"}


def test_parse_json_balance_ignores_delimiters_inside_strings():
    malformed = '{"text":"literal ] and }","items":[1,2}'

    parsed, error, _ = parse_json_text(malformed)

    assert error is None
    assert parsed == {"text": "literal ] and }", "items": [1, 2]}
