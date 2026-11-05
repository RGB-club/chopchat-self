import pytest

from knowledge_base_sync.manifest import ManifestError, fetch_manifest, parse_manifest

from conftest import make_manifest_raw


def test_parses_complete_manifest():
    m = parse_manifest(make_manifest_raw())
    assert m.platform == "td"
    assert m.collection == "td_knowledge"
    assert m.version == "2026-09-06T04:00:00Z"
    assert m.embedding_dim == 768
    assert m.file_size == 1024
    assert m.download_url == "https://bucket.example/presigned-get"


def test_safe_version_is_collection_name_safe():
    m = parse_manifest(make_manifest_raw())
    assert "/" not in m.safe_version
    assert m.safe_version.replace("T", "").replace(":", "").isdigit() is False
    # ISO timestamp with colons must not survive
    import re

    assert not re.search(r"[^A-Za-z0-9_-]", m.safe_version)


def test_missing_payload_raises():
    with pytest.raises(ManifestError):
        parse_manifest({"payload": None})


def test_missing_required_field_raises():
    raw = make_manifest_raw()
    del raw["payload"]["file_sha256"]
    with pytest.raises(ManifestError, match="file_sha256"):
        parse_manifest(raw)


def test_missing_download_url_raises():
    raw = make_manifest_raw()
    del raw["download_url"]
    with pytest.raises(ManifestError, match="download_url"):
        parse_manifest(raw)


def test_non_integer_size_raises():
    raw = make_manifest_raw(file_size="big")
    with pytest.raises(ManifestError, match="file_size"):
        parse_manifest(raw)


def test_parses_optional_stack_requirements():
    raw = make_manifest_raw(
        min_stack_version="0.3.0",
        min_gateway_version="0.1.2",
        stack_release={"latest": "0.4.0", "url": "https://releases.example"},
    )
    m = parse_manifest(raw)
    assert m.min_stack_version == "0.3.0"
    assert m.min_gateway_version == "0.1.2"
    assert m.stack_release["latest"] == "0.4.0"
    assert m.release_url == "https://releases.example"


def test_stack_requirements_default_to_none():
    m = parse_manifest(make_manifest_raw())
    assert m.min_stack_version is None
    assert m.min_gateway_version is None
    assert m.stack_release is None


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload
        self.status_code = 200

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, payload=None):
        self.payload = payload or make_manifest_raw()
        self.headers_seen = None

    def get(self, url, headers=None, timeout=None):
        self.headers_seen = headers
        self.url_seen = url
        return _FakeResponse(self.payload)


def test_fetch_manifest_without_key_sends_no_auth_header():
    # Anonymous bootstrap: no Authorization header at all.
    session = _FakeSession()
    raw = fetch_manifest("https://api.example/", None, session=session)
    assert session.headers_seen == {}
    assert "manifest" in session.url_seen
    assert raw["download_url"]


def test_fetch_manifest_with_key_sends_bearer_header():
    session = _FakeSession()
    fetch_manifest("https://api.example/", "nak_td_" + "a" * 48, session=session)
    assert session.headers_seen == {"Authorization": "Bearer nak_td_" + "a" * 48}
