import pytest

from kb_sync.config import ConfigError, load_config

from conftest import make_config


def base_env(**overrides):
    env = {
        "PLATFORM": "td",
        "KNOWLEDGE_API_URL": "https://knowledge.example/",
        "KNOWLEDGE_API_KEY": "nak_td_x",
    }
    env.update(overrides)
    return env


def test_loads_minimal_config_with_defaults(tmp_path):
    cfg = load_config(base_env(STATE_DIR=str(tmp_path)))
    assert cfg.platform == "td"
    assert cfg.knowledge_api_url == "https://knowledge.example"  # trailing slash stripped
    assert cfg.qdrant_url == "http://qdrant:6333"
    assert cfg.recover_mode == "server"
    assert cfg.sync_interval_seconds == 604800


def test_missing_api_key_raises():
    with pytest.raises(ConfigError, match="KNOWLEDGE_API_KEY"):
        load_config(base_env(KNOWLEDGE_API_KEY=""))


def test_invalid_platform_raises():
    with pytest.raises(ConfigError, match="PLATFORM"):
        load_config(base_env(PLATFORM="nope"))


def test_invalid_recover_mode_raises():
    with pytest.raises(ConfigError, match="RECOVER_MODE"):
        load_config(base_env(RECOVER_MODE="carrier-pigeon"))


def test_tiny_interval_raises():
    with pytest.raises(ConfigError, match="SYNC_INTERVAL_SECONDS"):
        load_config(base_env(SYNC_INTERVAL_SECONDS="10"))


def test_default_embedding_model(tmp_path):
    cfg = make_config(tmp_path)
    assert cfg.embedding_model == "nomic-embed-text"
