"""The website's managed-inference answer (knowledge_base_sync.inference)."""

import requests

from knowledge_base_sync.inference import InferenceSetting, fetch_inference_setting


class _Response:
    def __init__(self, status, body=None, bad_json=False):
        self.status_code = status
        self._body = body
        self._bad_json = bad_json

    def json(self):
        if self._bad_json:
            raise ValueError("not json")
        return self._body


class _Session:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def get(self, url, headers=None, timeout=None):
        self.calls.append((url, headers))
        if self.error:
            raise self.error
        return self.response


def _fetch(session, key="nak_td_x"):
    return fetch_inference_setting("https://chopchat.example/", key, session=session)


def test_enabled_key_gets_the_edge_address():
    session = _Session(_Response(200, {"enabled": True, "url": "https://inference.chopchat.example/"}))
    assert _fetch(session) == InferenceSetting(True, "https://inference.chopchat.example")
    url, headers = session.calls[0]
    assert url == "https://chopchat.example/api/knowledge/inference"
    assert headers == {"Authorization": "Bearer nak_td_x"}


def test_disabled_and_refused_keys_mean_off():
    assert _fetch(_Session(_Response(200, {"enabled": False, "url": "https://x"}))).enabled is False
    assert _fetch(_Session(_Response(401))) == InferenceSetting(False, "")
    assert _fetch(_Session(_Response(403))) == InferenceSetting(False, "")


def test_no_answer_keeps_things_as_they_are():
    assert _fetch(_Session(error=requests.ConnectionError("down"))) is None
    assert _fetch(_Session(_Response(404))) is None  # older website without the route
    assert _fetch(_Session(_Response(502))) is None
    assert _fetch(_Session(_Response(200, bad_json=True))) is None
    assert _fetch(_Session(_Response(200, {"url": "https://x"}))) is None
    assert _fetch(_Session(), key="") is None


def test_never_points_chat_at_a_plain_http_or_empty_address():
    assert _fetch(_Session(_Response(200, {"enabled": True, "url": "http://evil.example"}))) is None
    assert _fetch(_Session(_Response(200, {"enabled": True, "url": ""}))) is None
