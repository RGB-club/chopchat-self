import pytest
import requests

from knowledge_base_sync.stackgate import StackVersionError
from knowledge_base_sync.sync import KnowledgeSynchronizer, SyncError
from knowledge_base_sync.state import StateStore

from conftest import (
    TEST_VERIFY_KEY,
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
    cfg = config or make_config(
        tmp_path, manifest_verify_key=verify_key or TEST_VERIFY_KEY
    )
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
            "knowledge_base_sync.sync.fetch_manifest", lambda **kwargs: raw, raising=True,
        )
    return cfg, state, sync


def test_unsigned_manifest_is_refused(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    del raw["signature"]
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)
    from knowledge_base_sync.manifest import ManifestError

    with pytest.raises(ManifestError, match="unsigned"):
        sync.run_cycle()


def test_manifest_rollback_is_refused(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)
    state.save(applied_version="2026-09-07T00:00:00Z")
    from knowledge_base_sync.manifest import ManifestError

    with pytest.raises(ManifestError, match="rollback"):
        sync.run_cycle()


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
        "knowledge_base_sync.sync.fetch_manifest",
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

    from knowledge_base_sync.manifest import ManifestError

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

    from knowledge_base_sync.manifest import ManifestError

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


def test_up_to_date_repairs_missing_embedding_model(tmp_path, monkeypatch):
    # Model vanished (volume wiped between runs) — the up-to-date cycle must
    # re-pull it, not skip model checks until a new snapshot happens.
    raw = make_manifest_raw()
    ollama = FakeOllama(installed={"nomic-embed-text"})
    cfg, state, sync = make_sync(tmp_path, raw=raw, ollama=ollama, monkeypatch=monkeypatch)
    sync.run_cycle()

    ollama.installed.clear()
    ollama.pulled.clear()
    result = sync.run_cycle()

    assert result.status == "up_to_date"
    assert ollama.pulled == ["nomic-embed-text"]


def test_owui_function_installed(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    _gateway_get(monkeypatch, FILTER_SOURCE, headers={"X-Filter-Version": "9.9.9"})

    sync.run_cycle()

    fn = owui.get_function("td_knowledge_attribution")
    assert fn is not None
    assert fn["is_global"] is True
    assert "class Filter" in fn["content"]
    # The filter is pointed at this stack's gateway, with the requery
    # decision on — no manual valve editing in OWUI.
    assert owui.valves["td_knowledge_attribution"] == {
        "KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001",
        "REQUERY_DECISION": "auto",
    }


def test_owui_filter_valves_use_the_configured_gateway(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(
        tmp_path,
        config=make_config(tmp_path, knowledge_gateway_url="http://gateway.internal:8001"),
        raw=raw, openwebui=owui, monkeypatch=monkeypatch,
    )
    _gateway_get(monkeypatch, FILTER_SOURCE)

    sync.run_cycle()

    assert owui.valves["td_knowledge_attribution"]["KNOWLEDGE_GATEWAY_URL"] == \
        "http://gateway.internal:8001"


# ── Filter source: the gateway serves the filter it was built against ────────


class _FakeGatewayResponse:
    def __init__(self, body, status=200, headers=None):
        self.text = body
        self.status_code = status
        self.headers = headers or {}

    def json(self):
        import json
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.RequestException(f"HTTP {self.status_code}")


def _gateway_get(monkeypatch, body, status=200, headers=None):
    seen = {"url": None, "urls": []}

    def get(url, timeout=None):
        seen["urls"].append(url)
        if "/v1/filters/" in url:
            seen["url"] = url
        return _FakeGatewayResponse(body, status, headers)

    monkeypatch.setattr("knowledge_base_sync.sync.requests.get", get, raising=True)
    return seen


FILTER_SOURCE = "title: X\nversion: 9.9.9\nclass Filter:\n    pass\n"


def test_filter_comes_from_the_gateway(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    seen = _gateway_get(monkeypatch, FILTER_SOURCE, headers={"X-Filter-Version": "9.9.9"})

    sync.run_cycle()

    assert seen["url"] == "http://knowledge-gateway:8001/v1/filters/td_knowledge_attribution"
    fn = owui.get_function("td_knowledge_attribution")
    assert fn is not None
    assert "version: 9.9.9" in fn["content"]


def test_gateway_checksum_mismatch_is_refused(tmp_path, monkeypatch):
    """The gateway serves the checksum; the agent refuses a corrupt body."""
    import hashlib

    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    wrong = "f" * 64
    _gateway_get(monkeypatch, FILTER_SOURCE, headers={"X-Filter-Sha256": wrong})

    sync.run_cycle()

    assert owui.get_function("td_knowledge_attribution") is None


def test_unreachable_gateway_keeps_the_installed_filter(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)

    def boom(url, timeout=None):
        raise requests.ConnectionError("gateway down")

    monkeypatch.setattr("knowledge_base_sync.sync.requests.get", boom, raising=True)

    sync.run_cycle()  # must not raise — the snapshot still applies

    assert owui.get_function("td_knowledge_attribution") is None
    assert state.applied_version == raw["payload"]["version"]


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
    monkeypatch.setattr("knowledge_base_sync.sync.fetch_manifest", lambda **kwargs: raw, raising=True)
    monkeypatch.setattr("knowledge_base_sync.sync.requests.get", _fake_stream_get(artifact), raising=True)
    monkeypatch.setenv("KNOWLEDGE_DOWNLOAD_HOSTS", "bucket.example")

    result = sync.run_cycle()

    assert result.status == "applied"
    assert qdrant.uploaded == [qdrant.aliases["td_knowledge"]]


def _fake_stream_get(artifact: bytes):
    class Response:
        status_code = 200
        headers = {"Content-Length": str(len(artifact))}

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield artifact

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def get(url, stream=True, timeout=None, allow_redirects=True):
        return Response()

    return get


# ── Stack gate: an old stack never applies a new snapshot ─────────────────────

def test_min_stack_version_blocks_apply_and_touches_nothing(tmp_path, monkeypatch):
    raw = make_manifest_raw(make_manifest_payload(min_stack_version="0.4.0"))
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)

    with pytest.raises(StackVersionError, match="Update the self-host stack"):
        sync.run_cycle()

    assert sync.qdrant.aliases == {}          # nothing restored, nothing swapped
    assert state.applied_version is None


def test_old_gateway_version_blocks_apply(tmp_path, monkeypatch):
    raw = make_manifest_raw(make_manifest_payload(min_gateway_version="0.2.0"))
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)
    monkeypatch.setattr(
        "knowledge_base_sync.sync.GatewayFilterProvider.gateway_version",
        lambda self, platform: "0.1.0", raising=True,
    )

    with pytest.raises(StackVersionError, match="knowledge-gateway"):
        sync.run_cycle()

    assert sync.qdrant.aliases == {}


def test_unknown_gateway_version_does_not_block(tmp_path, monkeypatch):
    # gateway without the header / auth-protected: unknown never blocks
    raw = make_manifest_raw(make_manifest_payload(min_gateway_version="0.2.0"))
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)
    monkeypatch.setattr(
        "knowledge_base_sync.sync.GatewayFilterProvider.gateway_version",
        lambda self, platform: None, raising=True,
    )

    result = sync.run_cycle()

    assert result.status == "applied"


def test_update_hint_surfaces_without_blocking(tmp_path, monkeypatch):
    raw = make_manifest_raw(make_manifest_payload(
        stack_release={"latest": "0.4.0", "url": "https://releases.example"},
    ))
    cfg, state, sync = make_sync(tmp_path, raw=raw, monkeypatch=monkeypatch)

    result = sync.run_cycle()

    assert result.status == "applied"          # informational, never blocking
    assert sync.stack_update["latest"] == "0.4.0"


def test_platform_skills_come_from_the_gateway(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    skills = '{"platform": "td", "skills": [{"id": "td-x", "name": "td-x", "files": []}]}'

    def get(url, timeout=None):
        if "/v1/skills/" in url:
            return _FakeGatewayResponse(skills)
        return _FakeGatewayResponse(FILTER_SOURCE)

    monkeypatch.setattr("knowledge_base_sync.sync.requests.get", get, raising=True)
    sync.run_cycle()

    assert owui.skills == {"platform": "td", "ids": ["td-x"]}


def test_gateway_without_skills_route_is_fine(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)

    def get(url, timeout=None):
        if "/v1/skills/" in url:
            return _FakeGatewayResponse("not found", status=404)
        return _FakeGatewayResponse(FILTER_SOURCE)

    monkeypatch.setattr("knowledge_base_sync.sync.requests.get", get, raising=True)
    sync.run_cycle()

    assert owui.get_function("td_knowledge_attribution") is not None
    assert not hasattr(owui, "skills")


# ── Account banner: registered self-hosters are pointed at the managed site ──

def test_account_banner_always_shows_and_flags_registration(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    _gateway_get(monkeypatch, FILTER_SOURCE)

    # Registered (key set): the stack's OWUI points at the managed dashboard.
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    sync.run_cycle()
    assert owui.account_banner == "https://chopchat.io"
    assert owui.account_banner_registered is True

    # No key: the visitor may still have an account (e.g. attribution), so the
    # banner stays and only its wording changes to invite a sign-in — nobody is
    # locked out of their account.
    owui2 = FakeOpenWebUI()
    cfg2, state2, sync2 = make_sync(
        tmp_path, config=make_config(tmp_path, knowledge_api_key=""),
        raw=raw, openwebui=owui2, monkeypatch=monkeypatch,
    )
    sync2.run_cycle()
    assert owui2.account_banner == "https://chopchat.io"
    assert owui2.account_banner_registered is False


def test_account_banner_hidden_when_dashboard_url_blank(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(
        tmp_path, config=make_config(tmp_path, dashboard_url=""),
        raw=raw, openwebui=owui, monkeypatch=monkeypatch,
    )
    _gateway_get(monkeypatch, FILTER_SOURCE)

    sync.run_cycle()

    assert owui.account_banner is None


# ── Managed inference: the connection follows the dashboard switch ───────────

def _setting(monkeypatch, value):
    """What the website answers for the key's managed-inference switch."""
    from knowledge_base_sync.inference import InferenceSetting

    answer = value if value is None else InferenceSetting(*value)
    monkeypatch.setattr("knowledge_base_sync.sync.fetch_inference_setting",
                        lambda **kwargs: answer, raising=True)


def test_managed_inference_follows_the_dashboard_switch(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    _gateway_get(monkeypatch, FILTER_SOURCE)
    key = make_config(tmp_path).knowledge_api_key

    # Switch on: installed at the address the website names, remembered.
    _setting(monkeypatch, (True, "https://inference.example"))
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    sync.run_cycle()
    assert owui.managed == ("https://inference.example", key)
    assert state.get("managed_inference_url") == "https://inference.example"

    # Switch off (between cycles): the connection this agent installed goes.
    _setting(monkeypatch, (False, ""))
    owui.managed = None
    sync.ensure_managed_inference()
    assert owui.managed_removed == ("https://inference.example", key)
    assert state.get("managed_inference_url") == ""


def test_managed_inference_keeps_the_connection_without_an_answer(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    _gateway_get(monkeypatch, FILTER_SOURCE)
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    state.save(managed_inference_url="https://inference.example")
    _setting(monkeypatch, None)  # website unreachable
    sync.ensure_managed_inference()
    assert owui.managed is None and owui.managed_removed is None
    assert state.get("managed_inference_url") == "https://inference.example"


def test_managed_inference_url_overrides_the_address(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    _gateway_get(monkeypatch, FILTER_SOURCE)
    key = make_config(tmp_path).knowledge_api_key
    cfg_override = make_config(tmp_path, managed_inference_url="https://edge.test")

    # Switch on: the override address wins over the website's.
    _setting(monkeypatch, (True, "https://inference.example"))
    owui = FakeOpenWebUI()
    _, _, sync = make_sync(tmp_path, config=cfg_override, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    sync.run_cycle()
    assert owui.managed == ("https://edge.test", key)

    # An older website without the route: the explicit URL still installs.
    _setting(monkeypatch, None)
    owui2 = FakeOpenWebUI()
    _, state2, sync2 = make_sync(tmp_path, config=cfg_override, raw=raw, openwebui=owui2, monkeypatch=monkeypatch)
    state2.save(managed_inference_url="")
    sync2.ensure_managed_inference()
    assert owui2.managed == ("https://edge.test", key)


def test_managed_inference_off_removes_the_connection(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    _gateway_get(monkeypatch, FILTER_SOURCE)
    key = make_config(tmp_path).knowledge_api_key
    _setting(monkeypatch, (True, "https://inference.example"))
    owui = FakeOpenWebUI()
    _, state, sync = make_sync(
        tmp_path, config=make_config(tmp_path, managed_inference_off=True),
        raw=raw, openwebui=owui, monkeypatch=monkeypatch,
    )
    state.save(managed_inference_url="https://inference.example")
    sync.run_cycle()
    assert owui.managed is None
    assert owui.managed_removed == ("https://inference.example", key)
    assert state.get("managed_inference_url") == ""


# ── Failures leave nothing behind and never skip the Open WebUI setup ────────

def test_failed_upload_removes_the_downloaded_snapshot(tmp_path, monkeypatch):
    import hashlib

    from knowledge_base_sync.qdrant import QdrantError

    artifact = b"fake-snapshot-bytes"
    raw = make_manifest_raw(make_manifest_payload(
        file_sha256=hashlib.sha256(artifact).hexdigest(), file_size=len(artifact),
    ))
    cfg = make_config(tmp_path, recover_mode="agent")
    written = []

    class FailingQdrant(FakeQdrant):
        def upload_snapshot(self, collection, fileobj, filename):
            written.append(fileobj.name)
            raise QdrantError("disk full")

    sync = KnowledgeSynchronizer(config=cfg, state=StateStore(cfg.state_dir), qdrant=FailingQdrant(),
                                 ollama=FakeOllama(installed={"nomic-embed-text"}), openwebui=None)
    monkeypatch.setattr("knowledge_base_sync.sync.fetch_manifest", lambda **kwargs: raw, raising=True)
    monkeypatch.setattr("knowledge_base_sync.sync.requests.get", _fake_stream_get(artifact), raising=True)
    monkeypatch.setenv("KNOWLEDGE_DOWNLOAD_HOSTS", "bucket.example")

    with pytest.raises(QdrantError):
        sync.run_cycle()
    import os
    assert written and not os.path.exists(written[0])


def test_one_failing_owui_step_does_not_stop_the_others(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()

    def broken(*a, **kw):
        raise KeyError("id")  # e.g. a malformed skill package
    owui.sync_skills = broken
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    sync._filter_provider = _StaticProvider()

    result = sync.run_cycle()

    assert result.status == "applied"
    assert owui.get_function("td_knowledge_attribution") is not None
    assert owui.account_banner is not None  # the banner step still ran


class _StaticProvider:
    def __call__(self, platform):
        return "class Filter: pass\n"

    def gateway_version(self, platform):
        return None

    def skills(self, platform):
        return [{"id": "x"}]


def test_main_loop_sets_up_owui_when_the_manifest_fails(tmp_path, monkeypatch):
    """An anonymous stack over its weekly limit (429) still gets its filter."""
    import knowledge_base_sync.__main__ as main_mod
    from knowledge_base_sync.manifest import ManifestFetchError

    calls = []

    class FakeSync:
        stack_update = None

        def run_cycle(self):
            raise ManifestFetchError("knowledge API rate limit reached (429)")

        def converge_owui(self):
            calls.append("converge")

    cfg = make_config(tmp_path, knowledge_api_key="")
    monkeypatch.setattr(main_mod, "load_config", lambda: cfg)
    monkeypatch.setattr(main_mod, "build_synchronizer", lambda c, s: FakeSync())
    monkeypatch.setattr(main_mod, "HealthServer", lambda *a, **kw: type(
        "H", (), {"start": lambda self: None, "stop": lambda self: None})())

    def stop_after_first_sleep(_s):
        raise SystemExit(0)
    monkeypatch.setattr(main_mod.time, "sleep", stop_after_first_sleep)

    with pytest.raises(SystemExit):
        main_mod.main()
    assert calls == ["converge"]


def test_keyless_openai_default_is_checked_once_per_stack(tmp_path, monkeypatch):
    raw = make_manifest_raw()
    owui = FakeOpenWebUI()
    cfg, state, sync = make_sync(tmp_path, raw=raw, openwebui=owui, monkeypatch=monkeypatch)
    sync._filter_provider = _StaticProvider()

    sync.run_cycle()
    sync.run_cycle()
    sync.converge_owui()

    assert owui.openai_default_checks == 1
    assert state.get("openai_default_checked") is True
