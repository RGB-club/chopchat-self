import pytest

from knowledge_base_sync.config import ConfigError, load_config

from conftest import TEST_VERIFY_KEY, make_config


def base_env(**overrides):
    env = {
        "PLATFORM": "td",
        "KNOWLEDGE_API_URL": "https://knowledge.example/",
        "KNOWLEDGE_API_KEY": "nak_td_x",
        "MANIFEST_VERIFY_KEY": TEST_VERIFY_KEY,
    }
    env.update(overrides)
    return env


def test_loads_minimal_config_with_defaults(tmp_path):
    cfg = load_config(base_env(STATE_DIR=str(tmp_path)))
    assert cfg.platform == "td"
    assert cfg.knowledge_api_url == "https://knowledge.example"  # trailing slash stripped
    assert cfg.qdrant_url == "http://qdrant:6333"
    assert cfg.recover_mode == "agent"
    assert cfg.sync_interval_seconds == 604800


def test_missing_api_key_is_bootstrap_mode():
    # First run without registration: no key → anonymous bootstrap mode.
    cfg = load_config(base_env(KNOWLEDGE_API_KEY=""))
    assert cfg.knowledge_api_key == ""
    assert cfg.bootstrap_mode is True


def test_placeholder_api_key_is_bootstrap_mode():
    # The old .env.example told users to paste over a placeholder — a machine
    # that still carries it bootstraps anonymously instead of 401-looping.
    cfg = load_config(base_env(KNOWLEDGE_API_KEY="nak_td_paste-your-key-here"))
    assert cfg.bootstrap_mode is True


def test_valid_key_is_registered_mode():
    cfg = load_config(base_env(KNOWLEDGE_API_KEY="nak_td_" + "a" * 48))
    assert cfg.knowledge_api_key == "nak_td_" + "a" * 48
    assert cfg.bootstrap_mode is False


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


# ── Manifest key: built in, so self-hosting needs no setup ──────────────────

from knowledge_base_sync.config import BUILTIN_MANIFEST_VERIFY_KEYS  # noqa: E402


@pytest.mark.parametrize("platform", ["td", "vvvv"])
def test_builtin_manifest_key_when_env_is_empty(platform):
    """The documented zero-config path: no registration, no key in .env —
    the agent still verifies signatures with the platform's built-in key."""
    for empty in ({"MANIFEST_VERIFY_KEY": ""}, {}):
        env = base_env(PLATFORM=platform, KNOWLEDGE_API_KEY="", **empty)
        if not empty:
            env.pop("MANIFEST_VERIFY_KEY")
        cfg = load_config(env)
        assert cfg.manifest_verify_key == BUILTIN_MANIFEST_VERIFY_KEYS[platform]
        assert cfg.bootstrap_mode is True


def test_td_trusts_the_original_and_the_kms_key():
    keys = [k.strip() for k in BUILTIN_MANIFEST_VERIFY_KEYS["td"].split(",")]
    assert keys == ["19fc3c8d345609db660038636000c3c485ccf088905fb778026968ea472fcf94",
                    "2b2589481b3c30c7af10b7f4de1339151627797c0633b885259507a66ea8f526"]


def test_manifest_key_override_and_rotation_list():
    pair = f"{'a' * 64}, {'b' * 64}"
    assert load_config(base_env(MANIFEST_VERIFY_KEY=pair)).manifest_verify_key == pair


def test_malformed_manifest_key_is_refused():
    with pytest.raises(ConfigError, match="64-character hex"):
        load_config(base_env(MANIFEST_VERIFY_KEY="paste-key-here"))


def test_dashboard_url_defaults_to_the_platform_site():
    assert load_config(base_env()).dashboard_url == "https://chopchat.io"
    cfg = load_config(base_env(PLATFORM="vvvv", KNOWLEDGE_API_KEY="nak_vvvv_x"))
    assert cfg.dashboard_url == "https://vvvvibe.io"


def test_dashboard_url_override_and_empty():
    # Override is accepted (trailing slash stripped); an empty value disables
    # the account banner entirely.
    assert load_config(base_env(DASHBOARD_URL="https://example.test/")).dashboard_url == \
        "https://example.test"
    assert load_config(base_env(DASHBOARD_URL="")).dashboard_url == ""


def test_managed_inference_follows_the_dashboard_by_default():
    cfg = load_config(base_env())
    assert cfg.managed_inference_url == "" and cfg.managed_inference_off is False
    assert load_config(base_env(MANAGED_INFERENCE_URL="")).managed_inference_off is False
    assert cfg.inference_check_seconds == 600


def test_managed_inference_url_is_parsed_and_normalized():
    cfg = load_config(base_env(MANAGED_INFERENCE_URL="https://edge.example/"))
    assert cfg.managed_inference_url == "https://edge.example"


def test_managed_inference_can_be_switched_off():
    cfg = load_config(base_env(MANAGED_INFERENCE_URL="off"))
    assert cfg.managed_inference_off is True and cfg.managed_inference_url == ""


def test_inference_check_interval_is_validated():
    assert load_config(base_env(INFERENCE_CHECK_SECONDS="120")).inference_check_seconds == 120
    with pytest.raises(ConfigError):
        load_config(base_env(INFERENCE_CHECK_SECONDS="10"))

