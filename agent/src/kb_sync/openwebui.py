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

Requires OPENWEBUI_ADMIN_EMAIL / OPENWEBUI_ADMIN_PASSWORD. If they are not
configured the synchroniser skips function management (install the filter
manually via Admin → Functions).
"""

from __future__ import annotations

import hashlib
import logging

import requests

logger = logging.getLogger(__name__)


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
    ):
        self._base = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._timeout = timeout
        self._session = session or requests.Session()
        self._token: str | None = None

    def _auth_headers(self) -> dict:
        if self._token is None:
            try:
                r = self._session.post(
                    f"{self._base}/api/v1/auths/signin",
                    json={"email": self._email, "password": self._password},
                    timeout=self._timeout,
                )
                r.raise_for_status()
            except requests.RequestException as exc:
                raise OpenWebUIError(f"OWUI signin failed: {exc}") from exc
            token = r.json().get("token")
            if not token:
                raise OpenWebUIError("OWUI signin returned no token")
            self._token = token
        return {"Authorization": f"Bearer {self._token}"}

    def _request(self, method: str, path: str, **kwargs) -> dict:
        headers = {**self._auth_headers(), **kwargs.pop("headers", {})}
        try:
            r = self._session.request(
                method, f"{self._base}{path}", headers=headers,
                timeout=self._timeout, **kwargs,
            )
        except requests.RequestException as exc:
            raise OpenWebUIError(f"OWUI {method} {path} failed: {exc}") from exc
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
            merged = {**(stored if isinstance(stored, dict) else {}), **valves}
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
