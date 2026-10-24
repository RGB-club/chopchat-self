import pytest

from kb_sync.openwebui import OpenWebUIAdmin, OpenWebUIError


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
