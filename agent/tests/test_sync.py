import pytest

from kb_sync.sync import KnowledgeSynchronizer, SyncError
from kb_sync.state import StateStore

from conftest import (
    FakeOllama,
    FakeOpenWebUI,
    FakeQdrant,
    make_config,
    make_manifest_payload,
    make_manifest_raw,
    sign_payload,
)


def make_sync(tmp_path, config=None, qdrant=None, ollama=None, openwebui=None,
              raw=None, verify_key=None, monkeypatch=None):
    cfg = config or make_config(tmp_path, manifest_verify_key=verify_key)
    state = StateStore(cfg.state_dir)
    sync = KnowledgeSynchronizer(
        config=cfg,
        state=state,
        qdrant=qdrant or FakeQdrant(),
        ollama=ollama or FakeOllama(installed={"nomic-embed-text"}),
        openwebui=openwebui,
    )
    if monkeypatch is not None:
        monkeypatch.setattr(
            "kb_sync.sync.fetch_manifest", lambda **kwargs: raw, raising=True,
        )
    return cfg, state, sync


def test_fresh_install_applies_snapshot(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)

    result = sync.run_cycle()

    assert result.status == "applied"
    assert sync.qdrant.aliases["td_knowledge"] == "td_knowledge_v2026-09-06T04-00-00Z"
    assert state.applied_version == raw["payload"]["version"]
    # server mode → recover-from-url was used with the presigned URL
    assert sync.qdrant.recovered[0][1] == raw["download_url"]


def test_second_run_up_to_date(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)
    sync.run_cycle()

    result = sync.run_cycle()

    assert result.status == "up_to_date"
    assert len(sync.qdrant.recovered) == 1  # no second restore


def test_version_bump_prunes_old_physical(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)
    sync.run_cycle()

    monkeypatch.setattr(
        "kb_sync.sync.fetch_manifest",
        lambda **kwargs: make_manifest_raw(make_manifest_payload(version="2026-09-13T04:00:00Z")),
        raising=True,
    )
    result = sync.run_cycle()

    assert result.status == "applied"
    assert sync.qdrant.aliases["td_knowledge"] == "td_knowledge_v2026-09-13T04-00-00Z"
    assert "td_knowledge_v2026-09-06T04-00-00Z" in sync.qdrant.deleted
    # OWUI-visible alias name still resolves
    assert "td_knowledge" in sync.qdrant.aliases


def test_embedding_model_mismatch_blocks_apply(tmp_path, monkeypatch):
    raw = make_manifest_raw(make_manifest_payload(embedding_model="some-other-model"))
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)

    with pytest.raises(SyncError, match="embedding model mismatch"):
        sync.run_cycle()
    assert sync.qdrant.aliases == {}  # nothing touched


def test_signed_manifest_bad_signature_refused(tmp_path, monkeypatch, keypair):
    pub, signing = keypair
    payload = make_manifest_payload()
    raw = make_manifest_raw(payload, signature=sign_payload(payload, signing))
    # tamper after signing
    raw["payload"]["file_sha256"] = "b" * 64

    cfg, state, sync = make_sync(
        tmp_path, raw=raw, verify_key=pub, monkeypatch=monkeypatch,
    )

    from kb_sync.manifest import ManifestError

    with pytest.raises(ManifestError, match="signature"):
        sync.run_cycle()
    assert sync.qdrant.aliases == {}


def test_signed_manifest_good_signature_applies(tmp_path, monkeypatch, keypair):
    pub, signing = keypair
    payload = make_manifest_payload()
    raw = make_manifest_raw(payload, signature=sign_payload(payload, signing))
    cfg, state, sync = make_sync(
        tmp_path, raw=raw, verify_key=pub,
        ollama=FakeOllama(installed={"nomic-embed-text"}),
        monkeypatch=monkeypatch,
    )
    result = sync.run_cycle()
    assert result.status == "applied"


def test_platform_mismatch_refused(tmp_path, monkeypatch):
    raw = make_manifest_raw(make_manifest_payload(platform="vvvv"))
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)

    from kb_sync.manifest import ManifestError

    with pytest.raises(ManifestError, match="platform"):
        sync.run_cycle()


def test_real_collection_conflict_is_replaced(tmp_path, monkeypatch):
    # Defensive path: a REAL collection occupies the alias name before the
    # agent's first run — it gets replaced by the snapshot alias.
    raw = make_manifest_raw()
    qdrant = FakeQdrant(real_collections={"td_knowledge"}, fail_alias_once=True)
    cfg, state, sync = make_sync(
        tmp_path, raw=raw, qdrant=qdrant,
        ollama=FakeOllama(installed={"nomic-embed-text"}),
        monkeypatch=monkeypatch,
    )
    # Simulate Qdrant refusing alias creation while the real collection exists:
    # first point_alias_to call fails, then succeeds after deletion.

    result = sync.run_cycle()

    assert result.status == "applied"
    assert "td_knowledge" in qdrant.deleted          # real collection removed
    assert qdrant.aliases["td_knowledge"].startswith("td_knowledge_v")


def test_owui_function_installed(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)

    sync.run_cycle()

    fn = owui.get_function("td_knowledge_attribution")
    assert fn is not None
    assert fn["is_global"] is True
    assert "class Filter" in fn["content"]


def test_agent_mode_uploads_verified_download(tmp_path, monkeypatch):
    import hashlib

    artifact = b"fake-snapshot-bytes"
    raw = make_manifest_raw(make_manifest_payload(
        file_sha256=hashlib.sha256(artifact).hexdigest(),
        file_size=len(artifact),
    ))
    cfg = make_config(tmp_path, recover_mode="agent")
    state = StateStore(cfg.state_dir)
    qdrant = FakeQdrant()
    sync = KnowledgeSynchronizer(
        config=cfg, state=state, qdrant=qdrant,
        ollama=FakeOllama(installed={"nomic-embed-text"}),
        openwebui=None,
    )
    monkeypatch.setattr("kb_sync.sync.fetch_manifest", lambda **kwargs: raw, raising=True)
    monkeypatch.setattr("kb_sync.sync.requests.get", _fake_stream_get(artifact), raising=True)

    result = sync.run_cycle()

    assert result.status == "applied"
    assert qdrant.uploaded == [qdrant.aliases["td_knowledge"]]


def _fake_stream_get(artifact: bytes):
    class Response:
        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield artifact

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def get(url, stream=True, timeout=None):
        return Response()

    return get
