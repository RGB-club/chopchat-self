"""The plugin window's connections ("This PC") through the stack's relay.

The gateway serves what hosted filter-sync writes (placeholders for the relay
address and key); knowledge-base-sync replaces them and installs the result.
"""

import json
from urllib.parse import urlsplit

import requests

from knowledge_base_sync.openwebui import OpenWebUIAdmin
from knowledge_base_sync.sync import _replace_placeholders

from conftest import FakeOpenWebUI, make_config, make_manifest_raw
from test_sync import FILTER_SOURCE, _FakeGatewayResponse, make_sync

RELAY_PH = "http://chopchat-relay.placeholder"
KEY_PH = "__CHOPCHAT_RELAY_OWUI_KEY__"
GRANTS = [{"principal_type": "user", "principal_id": "*", "permission": "read"}]
HEADERS = {"X-User-Id": "{{USER_ID}}", "X-OpenWebUI-Chat-Id": "{{CHAT_ID}}",
           "X-OpenWebUI-Message-Id": "{{MESSAGE_ID}}"}


def served(relay=RELAY_PH, key=KEY_PH):
    """What GET /v1/owui/window-connections answers (shape of filter-sync's
    window_connection_specs)."""
    def mcp(conn_id, service, name):
        return {"type": "mcp", "url": f"{relay}/w/mcp/{service}", "path": "", "auth_type": "bearer",
                "key": key, "forward_cookies": False, "headers": dict(HEADERS),
                "config": {"enable": True, "access_grants": GRANTS},
                "info": {"id": conn_id, "name": name, "description": "x"}}
    return {
        "relay_placeholder": RELAY_PH, "key_placeholder": KEY_PH, "sha256": "0" * 64,
        "machines": [{"id": "this-pc", "name": "This PC", "enabled": True, "url": f"{relay}/w",
                      "path": "/openapi.json", "key": key, "auth_type": "bearer", "forward_cookies": False,
                      "config": {"access_grants": GRANTS}}],
        "tool_servers": [mcp("tdmcp", "tdmcp", "TDMCP"), mcp("sim", "sim", "Simulator")],
        "retired_tool_servers": ["window-tdmcp", "window-sim"],
        "openai": [{"url": f"{relay}/w/llm/v1", "key": key,
                    "config": {"enable": True, "tags": [], "prefix_id": "", "model_ids": [],
                               "connection_type": "external", "headers": dict(HEADERS)}}],
    }


class _Resp:
    def __init__(self, status=200, body=None, html=False):
        self.status_code = status
        self._body = body
        self._html = html
        self.text = "<html>" if html else json.dumps(body)

    def json(self):
        if self._html:
            raise ValueError("not json")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class FakeOwuiSession:
    """A stateful OWUI admin API: machines (0.13.5) or terminal_servers (0.13.3),
    tool servers, OpenAI connections."""

    def __init__(self, machines_route=True):
        self.machines_route = machines_route
        self.terminals = [{"id": "my-own", "name": "Mine", "enabled": True}]
        self.tools = [{"type": "openapi", "url": "http://x", "info": {"id": "x"}}]
        self.openai = {"ENABLE_OPENAI_API": True, "OPENAI_API_BASE_URLS": ["https://api.openai.com/v1"],
                       "OPENAI_API_KEYS": ["sk-mine"], "OPENAI_API_CONFIGS": {"0": {"enable": True}}}
        self.writes = []

    def post(self, url, json=None, timeout=None):
        return _Resp(200, {"token": "jwt"})

    def request(self, method, url, headers=None, timeout=None, json=None, **_):
        path = urlsplit(url).path
        if json is not None:
            self.writes.append(path)
        if path == "/api/v1/configs/machines":
            if not self.machines_route:
                return _Resp(200, html=True)
            if method == "POST":
                self.terminals = json["MACHINE_CONNECTIONS"]
            return _Resp(200, {"MACHINE_CONNECTIONS": self.terminals})
        if path == "/api/v1/configs/terminal_servers":
            if method == "POST":
                self.terminals = json["TERMINAL_SERVER_CONNECTIONS"]
            return _Resp(200, {"TERMINAL_SERVER_CONNECTIONS": self.terminals})
        if path == "/api/v1/configs/tool_servers":
            if method == "POST":
                self.tools = json["TOOL_SERVER_CONNECTIONS"]
            return _Resp(200, {"TOOL_SERVER_CONNECTIONS": self.tools})
        if path == "/openai/config":
            return _Resp(200, self.openai)
        if path == "/openai/config/update":
            self.openai = json
            return _Resp(200, self.openai)
        return _Resp(404, {"detail": "no"})


def admin(session):
    return OpenWebUIAdmin("http://open-webui:8080", "admin@example.com", "pw", session=session)


def specs(relay="http://relay:8081", key="relay-key"):
    s = served()
    return _replace_placeholders({k: s[k] for k in ("machines", "tool_servers", "openai", "retired_tool_servers")},
                                 {RELAY_PH: relay, KEY_PH: key})


# ── OpenWebUIAdmin.apply_window_connections ──────────────────────────────────


def test_installs_beside_the_users_own_connections_on_owui_0135():
    session = FakeOwuiSession()
    result = admin(session).apply_window_connections(specs())
    assert result == {"machines": "created", "tool_servers": "created", "openai": "created"}
    assert [c["id"] for c in session.terminals] == ["my-own", "this-pc"]
    assert session.terminals[1]["url"] == "http://relay:8081/w" and session.terminals[1]["key"] == "relay-key"
    assert [(c.get("info") or {}).get("id") for c in session.tools] == ["x", "tdmcp", "sim"]
    assert session.openai["OPENAI_API_BASE_URLS"] == ["https://api.openai.com/v1", "http://relay:8081/w/llm/v1"]
    assert session.openai["OPENAI_API_KEYS"] == ["sk-mine", "relay-key"]
    assert session.openai["OPENAI_API_CONFIGS"]["0"] == {"enable": True}
    assert "/api/v1/configs/machines" in session.writes


def test_owui_0133_uses_terminal_servers():
    session = FakeOwuiSession(machines_route=False)
    assert admin(session).apply_window_connections(specs())["machines"] == "created"
    assert "/api/v1/configs/terminal_servers" in session.writes
    assert [c["id"] for c in session.terminals] == ["my-own", "this-pc"]


def test_a_rerun_writes_nothing_and_an_admins_switches_stay():
    session = FakeOwuiSession()
    owui = admin(session)
    owui.apply_window_connections(specs())
    session.writes.clear()
    assert owui.apply_window_connections(specs()) == {"machines": "unchanged", "tool_servers": "unchanged",
                                                       "openai": "unchanged"}
    assert session.writes == []
    # An admin turned all three off; a new key is installed, the switches stay off.
    session.terminals[1]["enabled"] = False
    session.tools[1]["config"]["enable"] = False
    session.openai["OPENAI_API_CONFIGS"]["1"]["enable"] = False
    result = owui.apply_window_connections(specs(key="new-key"))
    assert result == {"machines": "updated", "tool_servers": "updated", "openai": "updated"}
    assert session.terminals[1]["enabled"] is False and session.terminals[1]["key"] == "new-key"
    assert session.tools[1]["config"]["enable"] is False and session.tools[1]["key"] == "new-key"
    assert session.openai["OPENAI_API_CONFIGS"]["1"]["enable"] is False
    assert session.openai["OPENAI_API_KEYS"][1] == "new-key"


# ── KnowledgeSynchronizer.ensure_window_connections ──────────────────────────


class RecordingOpenWebUI(FakeOpenWebUI):
    def apply_window_connections(self, specs):
        self.window_specs = specs
        return {"machines": "created", "tool_servers": "created", "openai": "created"}


def _gateway(monkeypatch, window_status=200):
    def get(url, timeout=None):
        if url.endswith("/v1/owui/window-connections"):
            if window_status == 404:
                return _FakeGatewayResponse("not found", status=404)
            return _FakeGatewayResponse(json.dumps(served()))
        if "/v1/skills/" in url:
            return _FakeGatewayResponse("not found", status=404)
        return _FakeGatewayResponse(FILTER_SOURCE)
    monkeypatch.setattr("knowledge_base_sync.sync.requests.get", get, raising=True)


def test_the_cycle_installs_them_with_the_stacks_relay(tmp_path, monkeypatch):
    _gateway(monkeypatch)
    owui = RecordingOpenWebUI()
    cfg = make_config(tmp_path, relay_owui_url="http://relay:8081", relay_owui_key="relay-key")
    _, _, sync = make_sync(tmp_path, config=cfg, raw=make_manifest_raw(), openwebui=owui, monkeypatch=monkeypatch)
    sync.run_cycle()
    text = json.dumps(owui.window_specs)
    assert RELAY_PH not in text and KEY_PH not in text
    assert owui.window_specs["machines"][0]["url"] == "http://relay:8081/w"
    assert owui.window_specs["openai"][0]["key"] == "relay-key"


def test_without_a_relay_nothing_is_installed(tmp_path, monkeypatch):
    _gateway(monkeypatch)
    owui = RecordingOpenWebUI()
    _, _, sync = make_sync(tmp_path, raw=make_manifest_raw(), openwebui=owui, monkeypatch=monkeypatch)
    sync.run_cycle()
    assert not hasattr(owui, "window_specs")


def test_an_older_gateway_is_fine(tmp_path, monkeypatch):
    _gateway(monkeypatch, window_status=404)
    owui = RecordingOpenWebUI()
    cfg = make_config(tmp_path, relay_owui_url="http://relay:8081", relay_owui_key="relay-key")
    _, _, sync = make_sync(tmp_path, config=cfg, raw=make_manifest_raw(), openwebui=owui, monkeypatch=monkeypatch)
    sync.run_cycle()
    assert not hasattr(owui, "window_specs")
    assert owui.get_function("td_knowledge_attribution") is not None


def test_config_reads_the_relay(tmp_path):
    from knowledge_base_sync.config import load_config
    cfg = load_config({"PLATFORM": "td", "KNOWLEDGE_API_URL": "https://chopchat.io",
                       "RELAY_OWUI_URL": "http://relay:8081/", "RELAY_OWUI_KEY": " k "})
    assert (cfg.relay_owui_url, cfg.relay_owui_key) == ("http://relay:8081", "k")


def test_config_reads_the_relay_key_from_a_file(tmp_path):
    from knowledge_base_sync.config import load_config
    keyfile = tmp_path / "relay-owui.key"
    keyfile.write_text("generated-key\n", encoding="utf-8")
    base = {"PLATFORM": "td", "KNOWLEDGE_API_URL": "https://chopchat.io", "RELAY_OWUI_URL": "http://relay:8081"}
    assert load_config({**base, "RELAY_OWUI_KEY_FILE": str(keyfile)}).relay_owui_key == "generated-key"
    # An explicit key wins; a missing file means no key (connections skipped).
    assert load_config({**base, "RELAY_OWUI_KEY": "k", "RELAY_OWUI_KEY_FILE": str(keyfile)}).relay_owui_key == "k"
    assert load_config({**base, "RELAY_OWUI_KEY_FILE": str(tmp_path / "nope")}).relay_owui_key == ""


class ToolSearchSession(FakeOwuiSession):
    def __init__(self, enabled=True):
        super().__init__()
        self.chat_cfg = {"ENABLE_TOOL_SEARCH": enabled, "TOOL_SEARCH_ALWAYS_LOADED": ["*knowledge*", "ask_user"],
                         "TOOL_SEARCH_DEFER_THRESHOLD": 400}

    def request(self, method, url, headers=None, timeout=None, json=None, **kw):
        if urlsplit(url).path == "/api/v1/chats/config":
            if method == "POST":
                self.writes.append("/api/v1/chats/config")
                self.chat_cfg = json
            return _Resp(200, self.chat_cfg)
        return super().request(method, url, headers=headers, timeout=timeout, json=json, **kw)


def test_the_windows_tdmcp_stays_loaded_under_tool_search():
    session = ToolSearchSession()
    s = {**specs(), "tool_search_always_loaded": ["tdmcp_*"]}
    owui = admin(session)
    assert owui.apply_window_connections(s)["tool_search"] == "updated"
    assert session.chat_cfg["TOOL_SEARCH_ALWAYS_LOADED"] == ["*knowledge*", "ask_user", "tdmcp_*"]
    assert session.chat_cfg["TOOL_SEARCH_DEFER_THRESHOLD"] == 400
    assert owui.apply_window_connections(s)["tool_search"] == "unchanged"
    off = ToolSearchSession(enabled=False)
    assert admin(off).apply_window_connections(s)["tool_search"] == "off"
    assert "/api/v1/chats/config" not in off.writes


def test_retired_window_ids_are_removed():
    """Plugins up to 0.6.1 used "window-tdmcp" / "window-sim"; the gateway now
    lists them as retired and an older cycle's copies go."""
    session = FakeOwuiSession()
    owui = admin(session)
    owui.apply_window_connections(specs())
    old = {**session.tools[1], "info": {**session.tools[1]["info"], "id": "window-tdmcp"}}
    session.tools = session.tools + [old]
    assert owui.apply_window_connections(specs())["tool_servers"] == "updated"
    assert [(c.get("info") or {}).get("id") for c in session.tools] == ["x", "tdmcp", "sim"]
    assert owui.apply_window_connections(specs())["tool_servers"] == "unchanged"
