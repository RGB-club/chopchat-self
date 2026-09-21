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


def test_creates_missing_filter_and_enables_global():
    s = StubSession()
    s.route("GET", "/api/v1/functions/", StubResponse([]))                      # pre-check
    s.route("POST", "/api/v1/functions/create", StubResponse({"id": FILTER_ID}))
    s.route("GET", "/api/v1/functions/", StubResponse([{"id": FILTER_ID, "is_global": False}]))  # post-check
    s.route("POST", f"/api/v1/functions/id/{FILTER_ID}/toggle/global", StubResponse({"id": FILTER_ID}))

    created = make_admin(s).upsert_filter(FILTER_ID, "name", "content-code")

    assert created is True
    urls = [c[1] for c in s.calls]
    assert any(url.endswith("/functions/create") for url in urls)
    assert any(url.endswith("/toggle/global") for url in urls)


def test_updates_existing_global_filter():
    s = StubSession()
    s.route("GET", "/api/v1/functions/", StubResponse([{"id": FILTER_ID, "is_global": True}]))
    s.route("POST", f"/api/v1/functions/id/{FILTER_ID}/update", StubResponse({"id": FILTER_ID}))
    s.route("GET", "/api/v1/functions/", StubResponse([{"id": FILTER_ID, "is_global": True}]))

    created = make_admin(s).upsert_filter(FILTER_ID, "name", "new-content")

    assert created is False
    urls = [(c[0], c[1]) for c in s.calls]
    assert ("POST", "http://open-webui:8080/api/v1/functions/id/td_knowledge_attribution/update") in urls
    assert not any("/toggle/global" in url for _, url in urls)


def test_signin_failure_raises():
    s = StubSession()
    s.signin_response = StubResponse({"detail": "invalid"}, status_code=401)
    with pytest.raises(OpenWebUIError, match="signin"):
        make_admin(s).get_function(FILTER_ID)
