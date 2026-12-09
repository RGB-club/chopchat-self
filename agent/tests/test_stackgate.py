import pytest

from knowledge_base_sync import __version__
from knowledge_base_sync.manifest import ManifestError, parse_manifest
from knowledge_base_sync.stackgate import (
    StackVersionError,
    check_stack_compat,
    is_outdated,
    parse_version,
    stack_update_hint,
)

from conftest import make_manifest_payload, make_manifest_raw


# ── version parsing ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("0.3.0", (0, 3, 0)),
    ("v0.3.0", (0, 3, 0)),
    ("0.2", (0, 2, 0)),
    ("0.11.3-arm64", (0, 11, 3)),
    ("0.3.0-dev", (0, 3, 0)),
    ("", None),
    (None, None),
    ("unknown", None),
])
def test_parse_version(text, expected):
    assert parse_version(text) == expected


def test_is_outdated_strict():
    assert is_outdated("0.2.0", "0.3.0")
    assert is_outdated("0.2", "0.2.1")
    assert not is_outdated("0.3.0", "0.3.0")
    assert not is_outdated("0.3.1", "0.3.0")
    # unparseable or absent never blocks
    assert not is_outdated("unknown", "0.3.0")
    assert not is_outdated("0.3.0", None)


# ── stack gate ────────────────────────────────────────────────────────────────

def manifest_with(**payload_overrides):
    return parse_manifest(make_manifest_raw(make_manifest_payload(**payload_overrides)))


def test_gate_passes_when_no_requirements():
    check_stack_compat(agent_version="0.3.0", gateway_version=None,
                       manifest=manifest_with())


def test_gate_passes_when_versions_sufficient():
    m = manifest_with(min_stack_version="0.3.0", min_gateway_version="0.1.0")
    check_stack_compat(agent_version="0.3.0", gateway_version="0.1.0", manifest=m)


def test_old_agent_raises_actionable_error():
    m = manifest_with(min_stack_version="0.4.0")
    with pytest.raises(StackVersionError, match="Update the self-host stack"):
        check_stack_compat(agent_version="0.3.0", gateway_version=None, manifest=m)
    # ManifestError subclass → the main loop already handles it
    assert issubclass(StackVersionError, ManifestError)


def test_old_gateway_raises_actionable_error():
    m = manifest_with(min_gateway_version="0.2.0",
                      stack_release={"latest": "0.4.0", "url": "https://releases.example"})
    with pytest.raises(StackVersionError) as excinfo:
        check_stack_compat(agent_version="0.3.0", gateway_version="0.1.0", manifest=m)
    assert "knowledge-gateway" in str(excinfo.value)
    assert "releases.example" in str(excinfo.value)


def test_unknown_gateway_version_does_not_block():
    # auth-protected filters / older gateway: only an explicitly lower
    # version blocks, an unknown one is skipped.
    m = manifest_with(min_gateway_version="9.9.9")
    check_stack_compat(agent_version="0.3.0", gateway_version=None, manifest=m)


def test_agent_min_blocks_even_with_new_gateway():
    m = manifest_with(min_stack_version="0.4.0", min_gateway_version="0.1.0")
    with pytest.raises(StackVersionError, match="knowledge-base-sync"):
        check_stack_compat(agent_version="0.3.0", gateway_version="9.9.9", manifest=m)


# ── update-available hint ─────────────────────────────────────────────────────

def test_update_hint_when_behind():
    m = manifest_with(stack_release={"latest": "0.4.0", "url": "https://releases.example/0.4.0"})
    hint = stack_update_hint("0.3.0", m)
    assert hint["latest"] == "0.4.0"


def test_no_update_hint_when_current_or_ahead():
    m = manifest_with(stack_release={"latest": "0.3.0", "url": "https://releases.example"})
    assert stack_update_hint("0.3.0", m) is None
    assert stack_update_hint("0.4.0", m) is None


def test_no_update_hint_without_release_pointer():
    assert stack_update_hint("0.2.0", manifest_with()) is None


# ── manifest parsing of the optional fields ───────────────────────────────────

def test_manifest_stack_fields_parse():
    m = manifest_with(
        min_stack_version="0.3.0",
        min_gateway_version="0.1.2",
        stack_release={"latest": "0.4.0", "url": "https://releases.example"},
    )
    assert m.min_stack_version == "0.3.0"
    assert m.min_gateway_version == "0.1.2"
    assert m.release_url == "https://releases.example"


def test_manifest_stack_fields_default_absent():
    m = manifest_with()
    assert m.min_stack_version is None
    assert m.min_gateway_version is None
    assert m.stack_release is None
    assert m.release_url == ""


def test_manifest_stack_release_must_be_object():
    # a garbage value must not crash the cycle — treat as absent
    m = manifest_with(stack_release="nope")
    assert m.stack_release is None


def test_agent_version_is_current():
    # guard: the gate's own version must match the shipped agent
    assert parse_version(__version__) == (0, 3, 10)
