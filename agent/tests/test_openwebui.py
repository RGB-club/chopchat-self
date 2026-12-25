import pytest

from knowledge_base_sync.openwebui import OpenWebUIAdmin, OpenWebUIError


class StubResponse:
    def __init__(self, json_body, status_code=200, text=""):
        self._json = json_body
        self.status_code = status_code
        self.text = text

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.RequestException(f"HTTP {self.status_code}")

    def json(self):
        if self._json is None:
            raise ValueError()
        return self._json


class StubSession:
    """Consuming queue keyed by (method, url-suffix)."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.signin_response = StubResponse({"token": "jwt-1"})
        self._queue: dict[tuple, list] = {}

    def route(self, method, path_suffix, *responses):
        self._queue.setdefault((method, path_suffix), []).extend(responses)

    def _take(self, method, url):
        for (m, suffix), responses in self._queue.items():
            if m == method and url.endswith(suffix):
                if len(responses) > 1:
                    return responses.pop(0)
                return responses[0]
        raise AssertionError(f"unexpected {method} {url}")

    def request(self, method, url, headers=None, timeout=None, **kwargs):
        self.calls.append((method, url, kwargs, headers))
        return self._take(method, url)

    def post(self, url, json=None, timeout=None):
        if url.endswith("/api/v1/auths/signin"):
            self.calls.append(("POST", url, {"json": json}, None))
            return self.signin_response
        self.calls.append(("POST", url, {"json": json}, None))
        return self._take("POST", url)


def make_admin(session):
    return OpenWebUIAdmin(
        base_url="http://open-webui:8080",
        email="admin@example.com",
        password="secret",
        session=session,
    )


FILTER_ID = "td_knowledge_attribution"


def _bodies(session, suffix):
    return [c[2].get("json") for c in session.calls if c[1].endswith(suffix)]


def test_creates_missing_filter_then_activates_and_enables_global():
    s = StubSession()
    s.route("GET", "/api/v1/functions/", StubResponse([]))                      # pre-check
    s.route("POST", "/api/v1/functions/create", StubResponse({"id": FILTER_ID}))
    # OWUI creates functions inactive and non-global
    s.route("GET", "/api/v1/functions/",
            StubResponse([{"id": FILTER_ID, "is_active": False, "is_global": False}]))
    s.route("POST", f"/api/v1/functions/id/{FILTER_ID}/toggle", StubResponse({"id": FILTER_ID}))
    s.route("POST", f"/api/v1/functions/id/{FILTER_ID}/toggle/global", StubResponse({"id": FILTER_ID}))

    created = make_admin(s).upsert_filter(FILTER_ID, "name", "content-code")

    assert created is True
    urls = [c[1] for c in s.calls]
    assert any(url.endswith(f"/{FILTER_ID}/toggle") for url in urls)
    assert any(url.endswith("/toggle/global") for url in urls)
    assert _bodies(s, "/functions/create")[0]["id"] == FILTER_ID


def test_update_sends_the_id_owui_requires():
    s = StubSession()
    s.route("GET", "/api/v1/functions/", StubResponse(
        [{"id": FILTER_ID, "is_active": True, "is_global": True,
          "meta": {"description": "old (sha256 0000000000000000)"}}]))
    s.route("POST", f"/api/v1/functions/id/{FILTER_ID}/update", StubResponse({"id": FILTER_ID}))

    created = make_admin(s).upsert_filter(FILTER_ID, "name", "new-content")

    assert created is False
    (form,) = _bodies(s, f"/{FILTER_ID}/update")
    assert form["id"] == FILTER_ID
    assert not any("/toggle" in c[1] for c in s.calls)


def test_unchanged_filter_is_not_rewritten():
    import hashlib

    marker = hashlib.sha256(b"same-content").hexdigest()[:16]
    s = StubSession()
    s.route("GET", "/api/v1/functions/", StubResponse(
        [{"id": FILTER_ID, "is_active": True, "is_global": True,
          "meta": {"description": f"filter (sha256 {marker})"}}]))

    make_admin(s).upsert_filter(FILTER_ID, "name", "same-content")

    assert not any(c[1].endswith("/update") for c in s.calls)


def test_valves_merge_over_stored_values():
    s = StubSession()
    s.route("GET", f"/api/v1/functions/id/{FILTER_ID}/valves",
            StubResponse({"TOP_K": 6, "KNOWLEDGE_GATEWAY_URL": "http://old:8001"}))
    s.route("POST", f"/api/v1/functions/id/{FILTER_ID}/valves/update", StubResponse({}))

    make_admin(s).set_valves(FILTER_ID, {"KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001"})

    (body,) = _bodies(s, "/valves/update")
    assert body == {"TOP_K": 6, "KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001"}



def test_valves_drop_stale_stored_default():
    s = StubSession()
    s.route("GET", f"/api/v1/functions/id/{FILTER_ID}/valves",
            StubResponse({"API_TIMEOUT_SECONDS": 15, "TOP_K": 6,
                          "KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001"}))
    s.route("POST", f"/api/v1/functions/id/{FILTER_ID}/valves/update", StubResponse({}))

    make_admin(s).set_valves(FILTER_ID, {"KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001"})

    (body,) = _bodies(s, "/valves/update")
    assert body == {"TOP_K": 6, "KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001"}


def test_valves_keep_admin_timeout():
    s = StubSession()
    stored = {"API_TIMEOUT_SECONDS": 40, "KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001"}
    s.route("GET", f"/api/v1/functions/id/{FILTER_ID}/valves", StubResponse(stored))

    make_admin(s).set_valves(FILTER_ID, {"KNOWLEDGE_GATEWAY_URL": "http://knowledge-gateway:8001"})

    assert not _bodies(s, "/valves/update")

def test_signin_failure_raises():
    s = StubSession()
    s.signin_response = StubResponse({"detail": "invalid"}, status_code=401)
    with pytest.raises(OpenWebUIError, match="signin"):
        make_admin(s).get_function(FILTER_ID)


def _package(sid="vvvv-patching"):
    return {"id": sid, "name": sid, "description": "d", "license": "CC-BY-SA-4.0",
            "files": [{"path": "SKILL.md", "content": "---\nname: x\n---\n"}]}


def test_sync_skills_creates_public_and_updates_existing():
    s = StubSession()
    s.route("GET", "/api/v1/skills/", StubResponse(
        [{"id": "vvvv-spreads", "is_active": True, "version_id": "v7",
          "meta": {"tags": ["vvvv", "gateway-bundle"]}}]))
    s.route("POST", "/api/v1/skills/create", StubResponse({"id": "vvvv-patching"}))
    s.route("POST", "/api/v1/skills/id/vvvv-spreads/update", StubResponse({"id": "vvvv-spreads"}))

    counts = make_admin(s).sync_skills("vvvv", [_package("vvvv-patching"), _package("vvvv-spreads")])

    assert counts == {"created": 1, "updated": 1, "disabled": 0, "failed": 0}
    (create,) = _bodies(s, "/api/v1/skills/create")
    assert create["access_grants"] == OpenWebUIAdmin.PUBLIC_READ
    (update,) = _bodies(s, "/vvvv-spreads/update")
    assert "access_grants" not in update and "is_active" not in update
    assert update["expected_version_id"] == "v7"


def test_sync_skills_switches_off_only_bundled_leftovers():
    s = StubSession()
    s.route("GET", "/api/v1/skills/", StubResponse([
        {"id": "vvvv-gone", "is_active": True, "meta": {"tags": ["vvvv", "gateway-bundle"]}},
        {"id": "admin-own", "is_active": True, "meta": {"tags": ["vvvv"]}},
    ]))
    s.route("POST", "/api/v1/skills/create", StubResponse({"id": "vvvv-patching"}))
    s.route("POST", "/api/v1/skills/id/vvvv-gone/toggle", StubResponse({"id": "vvvv-gone"}))

    counts = make_admin(s).sync_skills("vvvv", [_package()])

    assert counts["disabled"] == 1
    assert not any("admin-own" in c[1] for c in s.calls)


def test_sync_skills_without_skills_api_is_skipped():
    s = StubSession()
    s.route("GET", "/api/v1/skills/", StubResponse({"detail": "Not Found"}, status_code=404))
    counts = make_admin(s).sync_skills("vvvv", [_package()])
    assert counts["failed"] == 1


# ── Account banner (managed-site dashboard link) ─────────────────────────────

BANNERS = "/api/v1/configs/banners"


def _banner_posts(session):
    return [b for b in _bodies(session, BANNERS) if b]


def test_account_banner_added_and_admin_banners_kept():
    s = StubSession()
    s.route("GET", BANNERS, StubResponse(
        [{"id": "admin-1", "type": "warning", "title": "M", "content": "x",
          "dismissible": True, "timestamp": 1}]))
    s.route("POST", BANNERS, StubResponse([]))

    changed = make_admin(s).set_account_banner("https://chopchat.io")

    assert changed is True
    (body,) = _banner_posts(s)
    assert [b["id"] for b in body["banners"]] == ["admin-1", OpenWebUIAdmin.BANNER_ID]
    ours = body["banners"][-1]
    assert "https://chopchat.io/dashboard" in ours["content"]
    assert ours["dismissible"] is True


def test_account_banner_unchanged_is_not_rewritten():
    admin = make_admin(StubSession())
    stored = admin._account_banner("https://chopchat.io", True)  # exact stored shape
    s = StubSession()
    s.route("GET", BANNERS, StubResponse([stored]))

    changed = make_admin(s).set_account_banner("https://chopchat.io")

    assert changed is False
    assert not any(c[0] == "POST" and c[1].endswith(BANNERS) for c in s.calls)


def test_account_banner_unregistered_invites_a_sign_in():
    s = StubSession()
    s.route("GET", BANNERS, StubResponse([]))
    s.route("POST", BANNERS, StubResponse([]))

    make_admin(s).set_account_banner("https://chopchat.io", registered=False)

    (body,) = _banner_posts(s)
    ours = body["banners"][-1]
    assert "https://chopchat.io/dashboard" in ours["content"]
    assert "Sign in or create a free account" in ours["content"]


def test_account_banner_removed_when_disabled():
    s = StubSession()
    s.route("GET", BANNERS, StubResponse([
        {"id": OpenWebUIAdmin.BANNER_ID, "type": "info", "title": "Your account",
         "content": "gone", "dismissible": True, "timestamp": 1},
        {"id": "admin-1", "type": "warning", "title": "M", "content": "y",
         "dismissible": True, "timestamp": 2},
    ]))
    s.route("POST", BANNERS, StubResponse([]))

    changed = make_admin(s).set_account_banner(None)

    assert changed is True
    (body,) = _banner_posts(s)
    assert [b["id"] for b in body["banners"]] == ["admin-1"]


def test_account_banner_absent_and_disabled_is_a_noop():
    s = StubSession()
    s.route("GET", BANNERS, StubResponse([]))

    assert make_admin(s).set_account_banner(None) is False
    assert not any(c[0] == "POST" and c[1].endswith(BANNERS) for c in s.calls)


def test_account_banner_api_failure_is_non_fatal():
    s = StubSession()
    s.route("GET", BANNERS, StubResponse({"detail": "forbidden"}, status_code=403))

    assert make_admin(s).set_account_banner("https://chopchat.io") is False


MANAGED = "/openai/config"
# Open WebUI's only write route for OpenAI connections; a POST to
# /openai/config falls through to its API passthrough and is refused.
MANAGED_WRITE = "/openai/config/update"


def _openai_posts(session):
    return [c[2].get("json") for c in session.calls if c[0] == "POST" and c[1].endswith(MANAGED_WRITE)]


def test_managed_inference_connection_is_added():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse(
        {"OPENAI_API_BASE_URLS": [], "OPENAI_API_KEYS": [], "OPENAI_API_CONFIGS": {}}))
    s.route("POST", MANAGED_WRITE, StubResponse({}))

    changed = make_admin(s).ensure_managed_inference_connection("https://edge.test/", "nak_vvvv_x")

    assert changed is True
    (body,) = _openai_posts(s)
    assert body["OPENAI_API_BASE_URLS"] == ["https://edge.test/v1"]
    assert body["OPENAI_API_KEYS"] == ["nak_vvvv_x"]
    assert body["OPENAI_API_CONFIGS"]["0"]["enable"] is True


def test_managed_inference_connection_preserves_existing():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "OPENAI_API_BASE_URLS": ["https://byok.internal/v1"],
        "OPENAI_API_KEYS": ["master"],
        "OPENAI_API_CONFIGS": {"0": {"enable": True, "prefix_id": "byok"}},
    }))
    s.route("POST", MANAGED_WRITE, StubResponse({}))

    make_admin(s).ensure_managed_inference_connection("https://edge.test", "nak_vvvv_x")

    (body,) = _openai_posts(s)
    assert body["OPENAI_API_BASE_URLS"] == ["https://byok.internal/v1", "https://edge.test/v1"]
    assert body["OPENAI_API_KEYS"] == ["master", "nak_vvvv_x"]
    assert body["OPENAI_API_CONFIGS"]["0"]["prefix_id"] == "byok"
    # Open WebUI stores the form's switch as sent (None too): send it back.
    assert body["ENABLE_OPENAI_API"] is True


def test_managed_inference_keeps_a_switched_off_openai_api():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "ENABLE_OPENAI_API": False,
        "OPENAI_API_BASE_URLS": [], "OPENAI_API_KEYS": [], "OPENAI_API_CONFIGS": {},
    }))
    s.route("POST", MANAGED_WRITE, StubResponse({}))

    make_admin(s).ensure_managed_inference_connection("https://edge.test", "nak_vvvv_x")

    (body,) = _openai_posts(s)
    assert body["ENABLE_OPENAI_API"] is False


def test_managed_inference_connection_is_idempotent():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "OPENAI_API_BASE_URLS": ["https://edge.test/v1"],
        "OPENAI_API_KEYS": ["nak_vvvv_x"],
        "OPENAI_API_CONFIGS": {"0": {"enable": True, "tags": [{"name": "managed credits"}]}},
    }))

    assert make_admin(s).ensure_managed_inference_connection("https://edge.test", "nak_vvvv_x") is False
    assert not _openai_posts(s)


def test_an_older_managed_connection_gets_the_tag_the_picker_reads():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "OPENAI_API_BASE_URLS": ["https://openrouter.ai/api/v1", "https://edge.test/v1"],
        "OPENAI_API_KEYS": ["sk-own", "nak_vvvv_x"],
        "OPENAI_API_CONFIGS": {"0": {"enable": True}, "1": {"enable": True, "tags": [{"name": "team"}]}},
    }))
    s.route("POST", MANAGED_WRITE, StubResponse({}))

    assert make_admin(s).ensure_managed_inference_connection("https://edge.test", "nak_vvvv_x") is True
    (body,) = _openai_posts(s)
    assert body["OPENAI_API_CONFIGS"] == {
        "0": {"enable": True},
        "1": {"enable": True, "tags": [{"name": "team"}, {"name": "managed credits"}]},
    }


def test_managed_inference_connection_is_removed_and_others_keep_their_settings():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "OPENAI_API_BASE_URLS": ["https://edge.test/v1", "http://host.docker.internal:1234/v1"],
        "OPENAI_API_KEYS": ["nak_vvvv_x", "lm-studio"],
        "OPENAI_API_CONFIGS": {"0": {"enable": True}, "1": {"enable": True, "prefix_id": "lm"}},
    }))
    s.route("POST", MANAGED_WRITE, StubResponse({}))

    assert make_admin(s).remove_managed_inference_connection("https://edge.test") is True

    (body,) = _openai_posts(s)
    assert body["OPENAI_API_BASE_URLS"] == ["http://host.docker.internal:1234/v1"]
    assert body["OPENAI_API_KEYS"] == ["lm-studio"]
    assert body["OPENAI_API_CONFIGS"] == {"0": {"enable": True, "prefix_id": "lm"}}


def test_managed_inference_connection_is_found_by_the_account_key():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "OPENAI_API_BASE_URLS": ["https://api.openai.com/v1", "https://old-edge.test/v1"],
        "OPENAI_API_KEYS": ["sk-own", "nak_vvvv_x"],
        "OPENAI_API_CONFIGS": {},
    }))
    s.route("POST", MANAGED_WRITE, StubResponse({}))

    assert make_admin(s).remove_managed_inference_connection("", "nak_vvvv_x") is True
    (body,) = _openai_posts(s)
    assert body["OPENAI_API_BASE_URLS"] == ["https://api.openai.com/v1"]


def test_removing_leaves_a_stack_without_our_connection_alone():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "OPENAI_API_BASE_URLS": ["https://api.openai.com/v1"],
        "OPENAI_API_KEYS": ["sk-own"],
        "OPENAI_API_CONFIGS": {},
    }))

    assert make_admin(s).remove_managed_inference_connection("https://edge.test", "nak_vvvv_x") is False
    assert not _openai_posts(s)


def test_managed_inference_connection_empty_is_a_noop():
    s = StubSession()
    assert make_admin(s).ensure_managed_inference_connection("", "nak_vvvv_x") is False
    assert s.calls == []


# ── An expired sign-in ───────────────────────────────────────────────────────


def test_expired_token_signs_in_again_once():
    s = StubSession()
    s.route("GET", "/api/v1/configs/banners",
            StubResponse(None, status_code=401, text="expired"), StubResponse([]))
    s.signin_response = StubResponse({"token": "jwt-1"})
    admin = make_admin(s)

    assert admin._request("GET", "/api/v1/configs/banners") == []
    signins = [c for c in s.calls if c[1].endswith("/auths/signin")]
    assert len(signins) == 2


def test_a_second_401_is_an_error():
    s = StubSession()
    s.route("GET", "/api/v1/configs/banners", StubResponse(None, status_code=401, text="no"))
    with pytest.raises(OpenWebUIError, match="401"):
        make_admin(s)._request("GET", "/api/v1/configs/banners")
    assert len([c for c in s.calls if c[1].endswith("/auths/signin")]) == 2


# ── Waiting for Open WebUI on a fresh start ─────────────────────────────────


class _BootingSession(StubSession):
    """/health refuses `fail` times, then answers 200."""

    def __init__(self, fail):
        super().__init__()
        self.fail = fail
        self.health_calls = 0

    def get(self, url, timeout=None):
        assert url.endswith("/health")
        self.health_calls += 1
        if self.health_calls <= self.fail:
            import requests

            raise requests.ConnectionError("connection refused")
        return StubResponse({"status": True})


def _waiting_admin(session, ready_timeout=300):
    now = [0.0]
    admin = OpenWebUIAdmin(
        base_url="http://open-webui:8080", email="admin@example.com", password="secret",
        session=session, ready_timeout=ready_timeout,
        sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0],
    )
    return admin


def test_signin_waits_for_open_webui_to_boot():
    s = _BootingSession(fail=3)
    s.route("GET", f"/api/v1/functions/id/{FILTER_ID}", StubResponse(None, status_code=404))
    admin = _waiting_admin(s)
    assert admin._auth_headers() == {"Authorization": "Bearer jwt-1"}
    assert s.health_calls == 4


def test_wait_gives_up_after_timeout_then_signin_error_surfaces():
    s = _BootingSession(fail=10_000)
    s.signin_response = StubResponse(None, status_code=503)
    admin = _waiting_admin(s, ready_timeout=30)
    with pytest.raises(OpenWebUIError):
        admin._auth_headers()
    # waited ~30s in 5s steps, and only once per client
    assert 6 <= s.health_calls <= 8
    calls = s.health_calls
    with pytest.raises(OpenWebUIError):
        admin._auth_headers()
    assert s.health_calls == calls


def test_no_wait_by_default():
    s = _BootingSession(fail=10_000)
    admin = make_admin(s)
    admin._auth_headers()
    assert s.health_calls == 0


# ── Open WebUI's keyless default OpenAI connection ───────────────────────────


def test_keyless_openai_default_is_removed_and_others_move_up():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "ENABLE_OPENAI_API": True,
        "OPENAI_API_BASE_URLS": ["https://api.openai.com/v1", "http://relay:8081/w/llm/v1"],
        "OPENAI_API_KEYS": ["", "relay-key"],
        "OPENAI_API_CONFIGS": {"1": {"enable": True, "prefix_id": ""}},
    }))
    s.route("POST", MANAGED_WRITE, StubResponse({}))

    assert make_admin(s).remove_keyless_openai_default() is True
    (body,) = _openai_posts(s)
    assert body["OPENAI_API_BASE_URLS"] == ["http://relay:8081/w/llm/v1"]
    assert body["OPENAI_API_KEYS"] == ["relay-key"]
    assert body["OPENAI_API_CONFIGS"] == {"0": {"enable": True, "prefix_id": ""}}
    assert body["ENABLE_OPENAI_API"] is True


def test_openai_with_a_key_is_kept():
    s = StubSession()
    s.route("GET", MANAGED, StubResponse({
        "OPENAI_API_BASE_URLS": ["https://api.openai.com/v1"],
        "OPENAI_API_KEYS": ["sk-mine"],
        "OPENAI_API_CONFIGS": {},
    }))
    assert make_admin(s).remove_keyless_openai_default() is False
    assert not _openai_posts(s)
