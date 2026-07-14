from storage.env_store import load_env_values, mask_api_key, write_env_values


def test_mask_api_key_does_not_return_full_key():
    key = "test-secret-abcd"
    masked = mask_api_key(key)
    assert masked == "tes...abcd"
    assert key not in masked
    assert mask_api_key("short") == "已配置"


def test_write_env_values_writes_and_loads_key(tmp_path):
    env_path = tmp_path / ".env"
    write_env_values(env_path, {"OPENAI_API_KEY": "test-secret-0001"})
    assert load_env_values(env_path)["OPENAI_API_KEY"] == "test-secret-0001"


def test_write_env_values_updates_existing_key_and_preserves_other_values(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("OTHER=value\nOPENAI_API_KEY=old\n", encoding="utf-8")
    write_env_values(env_path, {"OPENAI_API_KEY": "test-secret-0002"})
    values = load_env_values(env_path)
    assert values["OTHER"] == "value"
    assert values["OPENAI_API_KEY"] == "test-secret-0002"


def test_write_env_values_removes_key_without_deleting_other_values(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text("OTHER=value\nOPENAI_API_KEY=test-secret-0003\nOPENAI_MODEL=gpt-4.1-mini\n", encoding="utf-8")
    write_env_values(env_path, {"OPENAI_API_KEY": None})
    values = load_env_values(env_path)
    assert "OPENAI_API_KEY" not in values
    assert values["OTHER"] == "value"
    assert values["OPENAI_MODEL"] == "gpt-4.1-mini"
