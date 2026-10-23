"""Open WebUI admin client — installs/updates the retrieval filter function.

Uses OWUI's admin REST API:
    POST /api/v1/auths/signin
    GET  /api/v1/functions/
    POST /api/v1/functions/create
    POST /api/v1/functions/id/{id}/update
    POST /api/v1/functions/id/{id}/toggle/global
    POST /api/v1/functions/id/{id}/valves/update

Requires OPENWEBUI_ADMIN_EMAIL / OPENWEBUI_ADMIN_PASSWORD. If they are not
configured the synchroniser skips function management (install the filter
manually via Admin → Functions).
"""

from __future__ import annotations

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

        ``valves`` are applied after the install so the filter can be pointed
        at this stack's gateway (and other deployment-specific settings)
        without an operator editing it in the OWUI UI.
        """
        existing = self.get_function(func_id)
        form = {
            "name": name,
            "type": "filter",
            "content": content,
            "meta": {"description": description},
        }
        if existing is None:
            logger.info("owui: creating function %s", func_id)
            self._request("POST", "/api/v1/functions/create", json={"id": func_id, **form})
            created = True
        else:
            logger.info("owui: updating function %s", func_id)
            self._request("POST", f"/api/v1/functions/id/{func_id}/update", json=form)
            created = False

        fn = self.get_function(func_id)
        if fn is not None and not fn.get("is_global"):
            logger.info("owui: enabling global flag for %s", func_id)
            self._request("POST", f"/api/v1/functions/id/{func_id}/toggle/global")

        if valves:
            self.set_valves(func_id, valves)
        return created

    def set_valves(self, func_id: str, valves: dict) -> None:
        """Write function valves. Warns (never raises) if OWUI lacks the route.

        A filter that cannot get its gateway URL fails open into "Knowledge
        unavailable", which is exactly the silent-degradation case the valves
        exist to prevent — so the log line is deliberately loud.
        """
        try:
            self._request("POST", f"/api/v1/functions/id/{func_id}/valves/update",
                          json=valves)  # OWUI takes the valves dict itself
            logger.info("owui: valves set for %s: %s", func_id,
                        ", ".join(sorted(valves)))
        except OpenWebUIError as exc:
            logger.warning(
                "owui: could not set valves for %s (%s) — set them in OWUI "
                "Admin → Functions → %s: %s",
                func_id, exc, func_id, valves,
            )
