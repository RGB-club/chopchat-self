"""Thin Qdrant REST admin client — snapshots, aliases, pruning.

Only the endpoints the synchroniser needs; no vendor SDK dependency.
All responses are checked for Qdrant's {"status": "ok", "result": ...} shape.
"""

from __future__ import annotations

import logging
import time
from typing import BinaryIO, Iterable

import requests

logger = logging.getLogger(__name__)


class QdrantError(RuntimeError):
    """Raised when Qdrant returns an error response."""


class QdrantAdmin:
    def __init__(
        self,
        base_url: str,
        timeout: int = 60,
        session: requests.Session | None = None,
        api_key: str | None = None,
    ):
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._session = session or requests.Session()
        self._headers = {"api-key": api_key} if api_key else {}

    # ── Response handling ─────────────────────────────────────────────────────

    def _request(self, method: str, path: str, **kwargs) -> dict:
        url = f"{self._base}{path}"
        kwargs.setdefault("timeout", self._timeout)
        kwargs.setdefault("headers", {})
        kwargs["headers"] = {**self._headers, **kwargs["headers"]}
        response = self._session.request(method, url, **kwargs)
        if response.status_code >= 400:
            raise QdrantError(f"{method} {path} → {response.status_code}: {response.text[:300]}")
        try:
            body = response.json()
        except ValueError as exc:
            raise QdrantError(f"{method} {path} returned non-JSON body") from exc
        if body.get("status") not in (None, "ok"):
            raise QdrantError(f"{method} {path} → status={body.get('status')}: {body}")
        return body.get("result", {})

    # ── Collections ───────────────────────────────────────────────────────────

    def list_collections(self) -> list[str]:
        result = self._request("GET", "/collections")
        return [c["name"] for c in result.get("collections", [])]

    def collection_exists(self, name: str) -> bool:
        return name in self.list_collections()

    def get_collection_status(self, name: str) -> str | None:
        result = self._request("GET", f"/collections/{name}")
        return result.get("status")

    def wait_collection_green(self, name: str, timeout_s: int = 1800, poll_s: float = 2.0) -> None:
        deadline = time.monotonic() + timeout_s
        last = None
        while time.monotonic() < deadline:
            try:
                last = self.get_collection_status(name)
            except QdrantError as exc:
                last = f"error: {exc}"
            if last == "green":
                return
            time.sleep(poll_s)
        raise QdrantError(f"collection {name!r} not green after {timeout_s}s (last: {last})")

    def delete_collection(self, name: str) -> None:
        logger.info("qdrant: deleting collection %s", name)
        self._request("DELETE", f"/collections/{name}", params={"timeout": 120})

    def prune_collection_prefix(self, prefix: str, keep: Iterable[str]) -> list[str]:
        """Delete collections whose name starts with prefix, except those in keep."""
        keep_set = set(keep)
        deleted = []
        for name in self.list_collections():
            if name.startswith(prefix) and name not in keep_set:
                self.delete_collection(name)
                deleted.append(name)
        return deleted

    # ── Snapshots ─────────────────────────────────────────────────────────────

    def recover_from_url(self, collection: str, url: str) -> None:
        """Restore a collection from a snapshot URL (Qdrant fetches the file)."""
        logger.info("qdrant: recovering %s from snapshot URL", collection)
        self._request(
            "PUT",
            f"/collections/{collection}/snapshots/recover",
            params={"wait": "true"},
            json={"location": url, "priority": "snapshot"},
            timeout=max(self._timeout, 600),
        )

    def upload_snapshot(self, collection: str, fileobj: BinaryIO, filename: str) -> None:
        """Restore a collection by uploading a snapshot file (agent-proxied)."""
        logger.info("qdrant: uploading snapshot into %s", collection)
        self._request(
            "POST",
            f"/collections/{collection}/snapshots/upload",
            params={"priority": "snapshot", "wait": "true"},
            files={"snapshot": (filename, fileobj)},
            timeout=max(self._timeout, 3600),
        )

    # ── Aliases ───────────────────────────────────────────────────────────────

    def list_alias_actions(self) -> list[dict]:
        result = self._request("GET", "/aliases")
        return result.get("aliases", [])

    def alias_targets(self, alias: str) -> list[str]:
        return [a["collection_name"] for a in self.list_alias_actions() if a["alias_name"] == alias]

    def point_alias_to(self, alias: str, collection: str) -> None:
        """Atomically (re)point alias → collection via one alias-actions call."""
        logger.info("qdrant: pointing alias %s → %s", alias, collection)
        actions: list[dict] = []
        if alias in {a["alias_name"] for a in self.list_alias_actions()}:
            actions.append({"delete_alias": {"alias_name": alias}})
        actions.append({"create_alias": {"alias_name": alias, "collection_name": collection}})
        self._request("POST", "/collections/aliases", json={"actions": actions})
