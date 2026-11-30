import pytest

from knowledge_base_sync.qdrant import QdrantAdmin, QdrantError


class StubResponse:
    def __init__(self, json_body=None, status_code=200, text="", result=None):
        if result is not None:
            json_body = {"status": "ok", "result": result}
        self.status_code = status_code
        self._json = json_body if json_body is not None else {"status": "ok", "result": {}}
        self.text = text or str(self._json)

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class StubSession:
    """Records requests; returns canned responses per (method, path suffix)."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.responses: dict[tuple, StubResponse] = {}

    def queue(self, method, path_suffix, response):
        self.responses[(method, path_suffix)] = response

    def request(self, method, url, **kwargs):
        for (m, suffix), response in self.responses.items():
            if m == method and url.endswith(suffix):
                self.calls.append((method, url, kwargs))
                return response
        raise AssertionError(f"unexpected request {method} {url} {kwargs}")


def make_client(session):
    return QdrantAdmin("http://qdrant:6333", timeout=5, session=session)


def test_list_collections():
    s = StubSession()
    s.queue("GET", "/collections", StubResponse(result={"collections": [{"name": "a"}, {"name": "b"}]}))
    assert make_client(s).list_collections() == ["a", "b"]


def test_error_response_raises():
    s = StubSession()
    s.queue("DELETE", "/collections/bad", StubResponse(status_code=500, text="boom"))
    with pytest.raises(QdrantError, match="500"):
        make_client(s).delete_collection("bad")


def test_recover_from_url_sends_location_and_priority():
    s = StubSession()
    s.queue("PUT", "/snapshots/recover", StubResponse())
    make_client(s).recover_from_url("col_v1", "https://bucket/file.snapshot")
    method, url, kwargs = s.calls[0]
    assert kwargs["json"] == {"location": "https://bucket/file.snapshot", "priority": "snapshot"}
    assert kwargs["params"]["wait"] == "true"


def test_point_alias_to_delete_and_add_atomically():
    s = StubSession()
    s.queue("GET", "/aliases", StubResponse(result={"aliases": [
        {"alias_name": "td_knowledge", "collection_name": "old_v1"},
    ]}))
    s.queue("POST", "/collections/aliases", StubResponse())
    make_client(s).point_alias_to("td_knowledge", "new_v2")
    method, url, kwargs = s.calls[-1]
    assert method == "POST"
    assert kwargs["json"] == {"actions": [
        {"delete_alias": {"alias_name": "td_knowledge"}},
        {"create_alias": {"alias_name": "td_knowledge", "collection_name": "new_v2"}},
    ]}


def test_point_alias_to_fresh_install_skips_delete():
    s = StubSession()
    s.queue("GET", "/aliases", StubResponse(result={"aliases": []}))
    s.queue("POST", "/collections/aliases", StubResponse())
    make_client(s).point_alias_to("td_knowledge", "new_v2")
    assert s.calls[-1][2]["json"] == {"actions": [
        {"create_alias": {"alias_name": "td_knowledge", "collection_name": "new_v2"}},
    ]}


def test_prune_keeps_current_and_foreign_collections():
    q = QdrantAdmin.__new__(QdrantAdmin)  # skip __init__ wiring
    inner = FakeInnerQdrant(["td_knowledge_v1", "td_knowledge_v2", "openwebui_x", "td_knowledge_v3"])
    q.list_collections = inner.list_collections
    q.delete_collection = inner.delete_collection
    deleted = q.prune_collection_prefix("td_knowledge_v", keep={"td_knowledge_v3"})
    assert deleted == ["td_knowledge_v1", "td_knowledge_v2"]
    assert inner.collections == {"openwebui_x", "td_knowledge_v3"}


class FakeInnerQdrant:
    def __init__(self, collections):
        self.collections = set(collections)
        self.deleted = []

    def list_collections(self):
        return sorted(self.collections)

    def delete_collection(self, name):
        self.deleted.append(name)
        self.collections.discard(name)
