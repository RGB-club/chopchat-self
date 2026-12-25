"""Open WebUI admin client — installs/updates the retrieval filter function.

Uses OWUI's admin REST API:
    POST /api/v1/auths/signin
    GET  /api/v1/functions/
    POST /api/v1/functions/create
    POST /api/v1/functions/id/{id}/update
    POST /api/v1/functions/id/{id}/toggle
    POST /api/v1/functions/id/{id}/toggle/global
    GET  /api/v1/functions/id/{id}/valves
    POST /api/v1/functions/id/{id}/valves/update
    GET  /api/v1/configs/banners
    POST /api/v1/configs/banners
    GET  /openai/config
    POST /openai/config

Requires OPENWEBUI_ADMIN_EMAIL / OPENWEBUI_ADMIN_PASSWORD. If they are not
configured the synchroniser skips function management (install the filter
manually via Admin → Functions).
"""

from __future__ import annotations

import hashlib
import logging
import time

import requests

logger = logging.getLogger(__name__)

# Old filter defaults that OWUI stored as explicit valves when the filter was
# first saved. A stored value equal to one of these is dropped so the filter's
# current default applies (mirrors STALE_DEFAULTS in the hosted filter-sync).
# An admin who set a different value keeps it.
STALE_VALVE_DEFAULTS: dict = {
    # 15 s until 2026-12-09 (filters td 1.11.3 / vvvv 1.10.2 default to 25 s)
    "API_TIMEOUT_SECONDS": 15,
}


# On our connection's models, so the chat's model picker can tell them from the
# owner's own ones with the same ids (infra owui/picker/modelSections.ts: keep
# equal). Open WebUI shows a connection's tags on its models.
MANAGED_TAG = "managed credits"


class OpenWebUIError(RuntimeError):
    pass


class OpenWebUIAdmin:
    def __init__(
        self,
        base_url: str,
        email: str,
        password: str,
        timeout: int = 30,
        session: requests.Session | None = None,
        ready_timeout: float = 0,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        self._base = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._timeout = timeout
        self._session = session or requests.Session()
        self._token: str | None = None
        # On a fresh `docker compose up` the agent reaches the filter step
        # (seconds after a fast snapshot download) before Open WebUI has
        # finished booting. Wait for its /health once, up to ready_timeout
        # seconds, instead of failing and leaving chat without the filter.
        self._ready_timeout = ready_timeout
        self._ready_checked = ready_timeout <= 0
        self._sleep = sleep
        self._clock = clock

    def wait_until_ready(self) -> bool:
        """Poll GET /health until Open WebUI answers 200 (once per client)."""
        if self._ready_checked:
            return True
        self._ready_checked = True
        deadline = self._clock() + self._ready_timeout
        logged = False
        while True:
            try:
                r = self._session.get(f"{self._base}/health", timeout=5)
                if r.status_code == 200:
                    if logged:
                        logger.info("owui: Open WebUI is up")
                    return True
            except requests.RequestException:
                pass
            if self._clock() >= deadline:
                logger.warning("owui: Open WebUI did not answer /health within %.0fs", self._ready_timeout)
                return False
            if not logged:
                logger.info("owui: waiting for Open WebUI to finish starting…")
                logged = True
            self._sleep(5)

    def _auth_headers(self) -> dict:
        if self._token is None:
            self.wait_until_ready()
            try:
                r = self._session.post(
                    f"{self._base}/api/v1/auths/signin",
                    json={"email": self._email, "password": self._password},
                    timeout=self._timeout,
                )
                r.raise_for_status()
            except requests.RequestException as exc:
                hint = (" — WEBUI_ADMIN_EMAIL / WEBUI_ADMIN_PASSWORD in .env must match the "
                        "admin account Open WebUI created on its FIRST start")
                status = getattr(getattr(exc, "response", None), "status_code", None)
                raise OpenWebUIError(
                    f"OWUI signin failed: {exc}{hint if status in (400, 401, 403) else ''}"
                ) from exc
            try:
                token = (r.json() or {}).get("token")
            except ValueError:
                token = None
            if not token:
                raise OpenWebUIError("OWUI signin returned no token")
            self._token = token
        return {"Authorization": f"Bearer {self._token}"}

    def _request(self, method: str, path: str, **kwargs) -> dict:
        extra = kwargs.pop("headers", {})
        # The agent runs for weeks, Open WebUI's sign-in token expires
        # (JWT_EXPIRES_IN, 4 weeks by default) and an admin can change the
        # password: on a 401 sign in again once instead of failing every
        # call until the container restarts.
        for attempt in (1, 2):
            headers = {**self._auth_headers(), **extra}
            try:
                r = self._session.request(
                    method, f"{self._base}{path}", headers=headers,
                    timeout=self._timeout, **kwargs,
                )
            except requests.RequestException as exc:
                raise OpenWebUIError(f"OWUI {method} {path} failed: {exc}") from exc
            if r.status_code == 401 and attempt == 1:
                logger.info("owui: sign-in expired — signing in again")
                self._token = None
                continue
            break
        if r.status_code >= 400:
            raise OpenWebUIError(f"OWUI {method} {path} → {r.status_code}: {r.text[:300]}")
        try:
            return r.json()
        except ValueError as exc:
            raise OpenWebUIError(f"OWUI {method} {path} returned non-JSON body") from exc

    def get_function(self, func_id: str) -> dict | None:
        functions = self._request("GET", "/api/v1/functions/")
        for fn in functions:
            if fn.get("id") == func_id:
                return fn
        return None

    def upsert_filter(
        self,
        func_id: str,
        name: str,
        content: str,
        description: str = "",
        valves: dict | None = None,
    ) -> bool:
        """Create or update a filter function. Returns True if it was created.

        The filter ends up active AND global: OWUI creates functions inactive
        and only runs global filters that are active. ``valves`` are merged
        over the stored ones afterwards, so the filter points at this stack's
        gateway while values an admin set in the OWUI UI stay.

        OWUI rewrites imports in stored content, so "unchanged" is decided by
        the content sha256 recorded in the description (same marker as the
        hosted installer) — an unchanged filter is not rewritten, which keeps
        OWUI's function version history to real changes.
        """
        marker = f"sha256 {hashlib.sha256(content.encode('utf-8')).hexdigest()[:16]}"
        existing = self.get_function(func_id)
        form = {
            "id": func_id,  # FunctionForm requires it on create AND update
            "name": name,
            "type": "filter",
            "content": content,
            "meta": {"description": f"{description} ({marker})".strip()},
        }
        if existing is None:
            logger.info("owui: creating function %s", func_id)
            self._request("POST", "/api/v1/functions/create", json=form)
            created = True
        elif marker in str((existing.get("meta") or {}).get("description") or ""):
            logger.info("owui: function %s unchanged", func_id)
            created = False
        else:
            logger.info("owui: updating function %s", func_id)
            self._request("POST", f"/api/v1/functions/id/{func_id}/update", json=form)
            created = False

        fn = self.get_function(func_id) or {}
        if not fn.get("is_active"):
            logger.info("owui: activating function %s", func_id)
            self._request("POST", f"/api/v1/functions/id/{func_id}/toggle")
        if not fn.get("is_global"):
            logger.info("owui: enabling global flag for %s", func_id)
            self._request("POST", f"/api/v1/functions/id/{func_id}/toggle/global")

        if valves:
            self.set_valves(func_id, valves)
        return created

    def set_valves(self, func_id: str, valves: dict) -> None:
        """Merge ``valves`` over the stored valves. Warns (never raises).

        OWUI replaces the whole valves dict on update, so the stored values
        are read first — otherwise every cycle would reset what an admin set.
        A filter that cannot get its gateway URL fails open into "Knowledge
        unavailable", which is exactly the silent-degradation case the valves
        exist to prevent — so the log line is deliberately loud.
        """
        try:
            stored = self._request("GET", f"/api/v1/functions/id/{func_id}/valves")
            kept = {k: v for k, v in (stored if isinstance(stored, dict) else {}).items()
                    if not (k in STALE_VALVE_DEFAULTS and v == STALE_VALVE_DEFAULTS[k])}
            merged = {**kept, **valves}
            if merged == stored:
                return
            self._request("POST", f"/api/v1/functions/id/{func_id}/valves/update",
                          json=merged)  # OWUI takes the valves dict itself
            logger.info("owui: valves set for %s: %s", func_id,
                        ", ".join(sorted(valves)))
        except OpenWebUIError as exc:
            logger.warning(
                "owui: could not set valves for %s (%s) — set them in OWUI "
                "Admin → Functions → %s: %s",
                func_id, exc, func_id, valves,
            )

    # ── Account banner ───────────────────────────────────────────────────────
    # A self-hoster manages credits, attribution and the self-host key on the
    # managed site — there is no self-hosted dashboard — so the agent points
    # the stack's OWUI at it with a banner on the new-chat screen.

    BANNER_ID = "chopchat-account"

    def set_account_banner(self, dashboard_url: str | None, registered: bool = True) -> bool:
        """Show (or clear) the "account" banner in OWUI.

        ``dashboard_url`` falsy removes the banner. ``registered`` only picks
        the call to action: a stack with a knowledge key is known to belong to
        an account holder; without one the visitor may still have an account
        (e.g. registered for attribution), so the banner still appears and
        invites a sign-in rather than leaving that user with nothing.
        ``/dashboard`` sends a signed-out visitor to the site's login by
        itself. Banners an admin set are preserved — only the banner with our
        id is touched, and only when its text actually changes, so a weekly
        cycle never rewrites (and never resets a user's dismissal of) an
        unchanged banner. Returns True when the stored banners changed.
        """
        try:
            stored = self._request("GET", "/api/v1/configs/banners")
        except OpenWebUIError as exc:
            logger.warning("owui: could not read banners (%s) — left unchanged", exc)
            return False
        stored = stored if isinstance(stored, list) else []
        others = [b for b in stored if b.get("id") != self.BANNER_ID]
        existing = next((b for b in stored if b.get("id") == self.BANNER_ID), None)
        wanted = self._account_banner(dashboard_url, registered) if dashboard_url else None

        if wanted is None and existing is None:
            return False
        if (wanted is not None and existing is not None
                and self._banner_sig(wanted) == self._banner_sig(existing)):
            return False

        banners = others + ([wanted] if wanted is not None else [])
        try:
            self._request("POST", "/api/v1/configs/banners", json={"banners": banners})
        except OpenWebUIError as exc:
            logger.warning(
                "owui: could not set the account banner (%s) — set it under "
                "Admin → Settings → Banners", exc,
            )
            return False
        logger.info("owui: account banner %s", "set" if wanted is not None else "removed")
        return True

    @staticmethod
    def _banner_sig(banner: dict) -> tuple:
        """The banner fields we manage. OWUI's timestamp is excluded so an
        unchanged banner is not rewritten on every cycle."""
        return (banner.get("type"), banner.get("title"),
                banner.get("content"), banner.get("dismissible"))

    def _account_banner(self, dashboard_url: str, registered: bool) -> dict:
        base = str(dashboard_url).rstrip("/")
        action = ("Open your dashboard →" if registered
                  else "Sign in or create a free account →")
        return {
            "id": self.BANNER_ID,
            "type": "info",
            "title": "Your account",
            "content": (
                "Manage your credits, attribution and self-host key on the "
                f'website. <a href="{base}/dashboard" target="_blank" '
                f'rel="noreferrer">{action}</a>'
            ),
            "dismissible": True,
            "timestamp": int(time.time()),
        }

    # ── Managed inference connection ─────────────────────────────────────────
    # A self-hoster who has opted a key into managed inference (dashboard) and
    # set MANAGED_INFERENCE_URL gets an OpenAI-compatible connection pointing
    # at the platform edge installed here. The credential is the stack's own
    # KNOWLEDGE_API_KEY (the same `nak_` key). Merged, never
    # destructive: existing connections — including admin-made ones — are
    # preserved. The opt-in is enforced at the website; a key without it simply
    # returns 403 and chat shows no managed models.

    def _write_openai_config(self, stored: dict, urls: list, keys: list, configs: dict) -> None:
        """POST /openai/config/update — Open WebUI's only write route for its
        OpenAI connections (there is no POST /openai/config). The form's
        ENABLE_OPENAI_API is stored as given, None included, so the stored
        switch is sent back unchanged."""
        self._request("POST", "/openai/config/update", json={
            "ENABLE_OPENAI_API": stored.get("ENABLE_OPENAI_API", True),
            "OPENAI_API_BASE_URLS": urls,
            "OPENAI_API_KEYS": keys,
            "OPENAI_API_CONFIGS": configs,
        })

    def ensure_managed_inference_connection(self, base_url: str, api_key: str) -> bool:
        """Install/refresh the managed-inference OpenAI connection. Best-effort:
        any failure is logged (with the manual fallback) and never raised."""
        if not base_url or not api_key:
            return False
        try:
            stored = self._request("GET", "/openai/config")
        except OpenWebUIError as exc:
            logger.warning(
                "owui: could not read the OpenAI config (%s) — add the "
                "managed-inference connection under Admin → Settings → Connections",
                exc,
            )
            return False
        stored = stored if isinstance(stored, dict) else {}
        urls = list(stored.get("OPENAI_API_BASE_URLS") or [])
        keys = list(stored.get("OPENAI_API_KEYS") or [])
        configs = dict(stored.get("OPENAI_API_CONFIGS") or {})
        while len(keys) < len(urls):
            keys.append("")

        target = base_url.rstrip("/") + "/v1"
        if target in urls:
            idx = urls.index(target)
            config = configs.get(str(idx)) or {}
            if (keys[idx] == api_key and config.get("enable", True)
                    and MANAGED_TAG in _tag_names(config)):
                return False
            keys[idx] = api_key
        else:
            idx = len(urls)
            urls.append(target)
            keys.append(api_key)
        config = configs.get(str(idx)) or {}
        tags = list(config.get("tags") or [])
        if MANAGED_TAG not in _tag_names(config):
            tags.append({"name": MANAGED_TAG})
        configs[str(idx)] = {**config, "enable": True, "tags": tags}

        try:
            self._write_openai_config(stored, urls, keys, configs)
        except OpenWebUIError as exc:
            logger.warning(
                "owui: could not install the managed-inference connection (%s) — "
                "add it under Admin → Settings → Connections: %s (key = your "
                "self-host api key). Chat keeps working without it.",
                exc, target,
            )
            return False
        logger.info("owui: managed-inference connection ready at %s", target)
        return True

    def remove_managed_inference_connection(self, base_url: str = "", api_key: str = "") -> bool:
        """Remove the managed-inference connection this agent installed.

        A connection is ours when its URL is the edge URL we installed
        (``base_url``) or its key is the stack's account key (``api_key``):
        that key is only ever a credential for our edge. Every other
        connection is kept, with its settings (they are stored by position, so
        the ones after a removed entry move up). Best-effort, never raises.
        """
        target = (base_url.rstrip("/") + "/v1") if base_url else ""
        if not target and not api_key:
            return False
        try:
            stored = self._request("GET", "/openai/config")
        except OpenWebUIError as exc:
            logger.warning("owui: could not read the OpenAI config (%s) — left unchanged", exc)
            return False
        stored = stored if isinstance(stored, dict) else {}
        urls = list(stored.get("OPENAI_API_BASE_URLS") or [])
        keys = list(stored.get("OPENAI_API_KEYS") or [])
        configs = dict(stored.get("OPENAI_API_CONFIGS") or {})
        while len(keys) < len(urls):
            keys.append("")

        keep = [
            i for i, url in enumerate(urls)
            if not ((target and url.rstrip("/") == target) or (api_key and keys[i] == api_key))
        ]
        if len(keep) == len(urls):
            return False
        new_configs = {str(n): configs[str(i)] for n, i in enumerate(keep) if str(i) in configs}
        try:
            self._write_openai_config(
                stored, [urls[i] for i in keep], [keys[i] for i in keep], new_configs
            )
        except OpenWebUIError as exc:
            logger.warning(
                "owui: could not remove the managed-inference connection (%s) — "
                "remove it under Admin → Settings → Connections", exc,
            )
            return False
        logger.info("owui: managed-inference connection removed")
        return True

    OPENAI_DEFAULT_URL = "https://api.openai.com/v1"

    def remove_keyless_openai_default(self) -> bool:
        """Remove the keyless ``https://api.openai.com/v1`` connection Open
        WebUI seeds on its first start.

        Without a key it can only fail, and Open WebUI asks it on every model
        list: a 401 at best, on an offline or firewalled machine a wait for the
        timeout before the model picker fills. Only that entry, only while it
        has no key; adding OpenAI later is the "+" in Admin → Connections
        (README). Returns True when it was removed; raises OpenWebUIError.
        """
        stored = self._request("GET", "/openai/config")
        stored = stored if isinstance(stored, dict) else {}
        urls = list(stored.get("OPENAI_API_BASE_URLS") or [])
        keys = list(stored.get("OPENAI_API_KEYS") or [])
        configs = dict(stored.get("OPENAI_API_CONFIGS") or {})
        keys += [""] * (len(urls) - len(keys))
        keep = [i for i, url in enumerate(urls)
                if not (str(url).rstrip("/") == self.OPENAI_DEFAULT_URL and not str(keys[i]).strip())]
        if len(keep) == len(urls):
            return False
        new_configs = {str(n): configs[str(i)] for n, i in enumerate(keep) if str(i) in configs}
        self._write_openai_config(stored, [urls[i] for i in keep], [keys[i] for i in keep], new_configs)
        logger.info("owui: removed Open WebUI's keyless default OpenAI connection "
                    "(add OpenAI with your key under Admin → Settings → Connections)")
        return True

    # ── Platform skills ──────────────────────────────────────────────────────
    # Same rules as the hosted installer (rag-pipeline install_owui_filters.py):
    # created readable by every user, updated in place (OWUI keeps no new
    # version for an unchanged update), switched off when they leave the
    # bundle. An admin's own skills and an admin's "off" are never touched.

    SKILL_BUNDLE_TAG = "gateway-bundle"
    PUBLIC_READ = [{"principal_type": "user", "principal_id": "*", "permission": "read"}]

    def sync_skills(self, platform: str, packages: list[dict]) -> dict:
        counts = {"created": 0, "updated": 0, "disabled": 0, "failed": 0}
        try:
            existing = {s.get("id"): s for s in self._request("GET", "/api/v1/skills/") or []}
        except OpenWebUIError as exc:
            logger.warning("owui: skills API unavailable (%s) — skipped", exc)
            counts["failed"] = len(packages)
            return counts
        wanted = set()
        for package in packages:
            tags = [platform, self.SKILL_BUNDLE_TAG]
            if package.get("license"):
                tags.append(str(package["license"]))
            form = {
                "id": package["id"],
                "name": package["name"],
                "description": package.get("description") or "",
                "files": package["files"],
                "meta": {"tags": tags},
            }
            wanted.add(form["id"])
            try:
                if form["id"] in existing:
                    # OWUI locks file updates to the version they were based on.
                    update = {**form, "expected_version_id": existing[form["id"]].get("version_id")}
                    self._request("POST", f"/api/v1/skills/id/{form['id']}/update", json=update)
                    counts["updated"] += 1
                else:
                    self._request("POST", "/api/v1/skills/create",
                                  json={**form, "is_active": True, "access_grants": self.PUBLIC_READ})
                    counts["created"] += 1
            except OpenWebUIError as exc:
                logger.warning("owui: skill %s not installed: %s", form["id"], exc)
                counts["failed"] += 1
        for skill_id, skill in existing.items():
            tags = (skill.get("meta") or {}).get("tags") or []
            if (skill_id not in wanted and self.SKILL_BUNDLE_TAG in tags and platform in tags
                    and skill.get("is_active")):
                try:
                    self._request("POST", f"/api/v1/skills/id/{skill_id}/toggle")
                    counts["disabled"] += 1
                except OpenWebUIError as exc:
                    logger.warning("owui: could not switch off skill %s: %s", skill_id, exc)
        return counts

    # ── The plugin window's connections ("This PC", through the local relay) ──

    def _machines(self) -> tuple[str, str, list]:
        """→ (route, key, connections). OWUI 0.13.5 calls terminal connections
        "machines"; 0.13.3 has only /terminal_servers (its /machines answers
        with the HTML page)."""
        try:
            data = self._request("GET", "/api/v1/configs/machines")
            if isinstance(data, dict) and "MACHINE_CONNECTIONS" in data:
                return "machines", "MACHINE_CONNECTIONS", list(data.get("MACHINE_CONNECTIONS") or [])
        except OpenWebUIError:
            pass
        data = self._request("GET", "/api/v1/configs/terminal_servers")
        data = data if isinstance(data, dict) else {}
        return "terminal_servers", "TERMINAL_SERVER_CONNECTIONS", list(data.get("TERMINAL_SERVER_CONNECTIONS") or [])

    def apply_window_connections(self, specs: dict) -> dict:
        """Install the chat window's machine, MCP connections and OpenAI
        connection (specs from the gateway, placeholders already replaced).

        Same rules as hosted filter-sync: merged by id, everything else kept,
        an admin's enable/disable switch kept. Returns {"machines": …,
        "tool_servers": …, "openai": …} with "created" / "updated" /
        "unchanged". Raises OpenWebUIError (the caller logs it)."""
        out = {}

        route, key, machines = self._machines()
        wanted = list(specs.get("machines") or [])
        ids = {m.get("id") for m in wanted}
        mine = {c.get("id"): c for c in machines if c.get("id") in ids}
        merged = [{**w, "enabled": mine[w["id"]].get("enabled", w.get("enabled", True))} if w["id"] in mine else w
                  for w in wanted]
        if len(mine) == len(wanted) and all(_has(mine.get(w["id"]), w) for w in merged):
            out["machines"] = "unchanged"
        else:
            others = [c for c in machines if c.get("id") not in ids]
            self._request("POST", f"/api/v1/configs/{route}", json={key: others + merged})
            out["machines"] = "updated" if mine else "created"

        data = self._request("GET", "/api/v1/configs/tool_servers")
        servers = list((data if isinstance(data, dict) else {}).get("TOOL_SERVER_CONNECTIONS") or [])
        wanted = list(specs.get("tool_servers") or [])

        def sid(c):
            return (c.get("info") or {}).get("id")
        ids = {sid(w) for w in wanted}
        # Ids the gateway no longer serves (e.g. "window-tdmcp", plugins up to
        # 0.6.1): removed where an older cycle installed them.
        retired = {r for r in specs.get("retired_tool_servers") or [] if isinstance(r, str)} - ids
        left = any(sid(c) in retired for c in servers)
        mine = {sid(c): c for c in servers if sid(c) in ids}
        merged = []
        for w in wanted:
            prev = mine.get(sid(w))
            if prev is not None:
                enable = (prev.get("config") or {}).get("enable", True)
                w = {**w, "config": {**(w.get("config") or {}), "enable": enable}}
            merged.append(w)
        if not left and len(mine) == len(wanted) and all(_has(mine.get(sid(w)), w) for w in merged):
            out["tool_servers"] = "unchanged"
        else:
            others = [c for c in servers if sid(c) not in ids | retired]
            self._request("POST", "/api/v1/configs/tool_servers", json={"TOOL_SERVER_CONNECTIONS": others + merged})
            out["tool_servers"] = "updated" if mine else "created"

        stored = self._request("GET", "/openai/config")
        stored = stored if isinstance(stored, dict) else {}
        urls = [str(u).rstrip("/") for u in stored.get("OPENAI_API_BASE_URLS") or []]
        keys = list(stored.get("OPENAI_API_KEYS") or [])
        keys += [""] * (len(urls) - len(keys))
        configs = dict(stored.get("OPENAI_API_CONFIGS") or {})
        changed, created = False, False
        for conn in specs.get("openai") or []:
            url = str(conn["url"]).rstrip("/")
            idx = urls.index(url) if url in urls else -1
            existing = configs.get(str(idx)) if idx >= 0 else None
            config = dict(conn.get("config") or {})
            if existing is not None:
                config["enable"] = existing.get("enable", config.get("enable", True))
                if keys[idx] == conn["key"] and all(existing.get(k) == v for k, v in config.items()):
                    continue
            if idx < 0:
                idx, created = len(urls), True
                urls.append(url)
                keys.append(conn["key"])
            else:
                keys[idx] = conn["key"]
            configs[str(idx)] = {**(existing or {}), **config}
            changed = True
        if changed:
            self._request("POST", "/openai/config/update", json={
                "ENABLE_OPENAI_API": stored.get("ENABLE_OPENAI_API", True),
                "OPENAI_API_BASE_URLS": urls, "OPENAI_API_KEYS": keys, "OPENAI_API_CONFIGS": configs,
            })
        out["openai"] = ("created" if created else "updated") if changed else "unchanged"

        # Tool Search would defer the window's TDMCP tools (large schemas) and
        # local models then never call them: keep the patterns the gateway
        # names loaded (hosted filter-sync does the same).
        patterns = [p for p in specs.get("tool_search_always_loaded") or [] if isinstance(p, str) and p]
        if patterns:
            cfg = self._request("GET", "/api/v1/chats/config")
            cfg = cfg if isinstance(cfg, dict) else {}
            loaded = cfg.get("TOOL_SEARCH_ALWAYS_LOADED") or []
            if isinstance(loaded, str):
                loaded = [p.strip() for p in loaded.split(",") if p.strip()]
            missing = [p for p in patterns if p not in loaded]
            if not cfg.get("ENABLE_TOOL_SEARCH"):
                out["tool_search"] = "off"
            elif not missing:
                out["tool_search"] = "unchanged"
            else:
                self._request("POST", "/api/v1/chats/config",
                              json={**cfg, "TOOL_SEARCH_ALWAYS_LOADED": list(loaded) + missing})
                out["tool_search"] = "updated"
        return out


def _tag_names(config: dict) -> list:
    return [t.get("name") for t in config.get("tags") or [] if isinstance(t, dict)]


def _has(stored: dict | None, wanted: dict) -> bool:
    """True when OWUI's stored entry carries every field we set, as we set it.
    OWUI adds and normalises fields of its own, so whole-entry equality would
    rewrite the connection on every cycle (filter-sync compares the same way)."""
    return stored is not None and all(stored.get(k) == v for k, v in wanted.items())
