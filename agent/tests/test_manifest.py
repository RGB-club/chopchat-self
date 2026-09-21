import pytest

from kb_sync.manifest import ManifestError, parse_manifest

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
