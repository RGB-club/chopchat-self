import pytest

from knowledge_base_sync.ollama import OllamaAdmin, OllamaError


class StubResponse:
    def __init__(self, json_body=None, lines=None, status_code=200):
        self._json = json_body or {}
        self._lines = lines or []
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.RequestException(f"HTTP {self.status_code}")

    def json(self):
        return self._json

    def iter_lines(self):
        import json

        for line in self._lines:
            yield json.dumps(line).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class StubSession:
    def __init__(self, tags_response=None, pull_response=None):
        self._tags = tags_response or StubResponse({"models": [{"name": "nomic-embed-text:latest"}]})
        self._pull = pull_response
        self.pull_calls: list[dict] = []

    def get(self, url, timeout=None):
        assert url.endswith("/api/tags")
        return self._tags

    def post(self, url, json=None, timeout=None, **kwargs):
        assert url.endswith("/api/pull")
        self.pull_calls.append(json)
        return self._pull


def test_has_model_untagged_matches_latest_tag():
    session = StubSession()
    admin = OllamaAdmin("http://ollama:11434", session=session)
    assert admin.ensure_model("nomic-embed-text") is True
    assert session.pull_calls == []


def test_missing_model_is_pulled():
    session = StubSession(tags_response=StubResponse({"models": []}))
    lines = [{"status": "pulling manifest"}, {"status": "success"}]
    session._pull = StubResponse(lines=lines)
    admin = OllamaAdmin("http://ollama:11434", session=session)
    assert admin.ensure_model("nomic-embed-text") is False
    assert session.pull_calls == [{"name": "nomic-embed-text", "stream": True}]


def test_pinned_tag_required_exactly():
    session = StubSession(pull_response=StubResponse(lines=[{"status": "success"}]))
    admin = OllamaAdmin("http://ollama:11434", session=session)
    # a tagged model is NOT satisfied by an untagged install
    assert admin.ensure_model("nomic-embed-text:v1.5") is False


def test_pull_error_line_raises():
    session = StubSession(pull_response=StubResponse(lines=[{"error": "pull model manifest: file does not exist"}]))
    admin = OllamaAdmin("http://ollama:11434", session=session)
    with pytest.raises(OllamaError, match="does not exist"):
        admin.pull("nope")
