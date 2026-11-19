"""Knowledge manifest client and parsing.

Manifest shape (produced by the RGB Club publisher, relayed by the website):

    {
      "payload": {
        "platform": "td",
        "collection": "td_knowledge",
        "version": "2026-09-06T04:00:00Z",
        "file_key": "knowledge/td/snapshots/td_knowledge_20260906T040000Z.snapshot",
        "file_sha256": "<hex sha256 of the artifact>",
        "file_size": 123456789,
        "embedding_model": "nomic-embed-text",
        "embedding_dim": 768,
        "vector_distance": "Cosine",
        "created_at": "2026-09-06T04:05:00Z",
        "min_stack_version": "0.3.0",   # optional: lowest knowledge-base-sync that may apply
        "min_gateway_version": "0.1.2", # optional: lowest gateway image allowed
        "stack_release": {"latest": "0.4.0", "url": "https://…/releases"}
      },
      "signature": "<base64 Ed25519 over canonical payload JSON>",
      "download_url": "<presigned GET url, injected by the website>",
      "download_expires_at": "2026-09-06T04:35:00Z"
    }
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)

_SAFE_VERSION_RE = re.compile(r"[^A-Za-z0-9_-]")


class ManifestError(ValueError):
    """Raised when a manifest is missing required fields or is inconsistent."""


class ManifestFetchError(RuntimeError):
    """Raised when the knowledge API rejects the request (bad key, rate limit…)."""


@dataclass(frozen=True)
class Manifest:
    platform: str
    collection: str
    version: str
    file_key: str
    file_sha256: str
    file_size: int
    embedding_model: str
    embedding_dim: int
    vector_distance: str
    created_at: str
    signature: str | None
    download_url: str
    download_expires_at: str | None
    # Optional stack requirements + release pointer (see stackgate).
    min_stack_version: str | None = None
    min_gateway_version: str | None = None
    stack_release: dict | None = None

    @property
    def safe_version(self) -> str:
        """Version string safe for use inside a collection name."""
        return _SAFE_VERSION_RE.sub("-", self.version)

    @property
    def release_url(self) -> str:
        """Changelog/release page URL from stack_release, if any."""
        return str((self.stack_release or {}).get("url") or "")


def parse_manifest(raw: dict) -> Manifest:
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        raise ManifestError("manifest is missing the payload object")

    required = (
        "platform", "collection", "version", "file_key",
        "file_sha256", "file_size", "embedding_model", "embedding_dim",
    )

    missing = [k for k in required if payload.get(k) in (None, "")]
    if missing:
        raise ManifestError(f"manifest payload missing fields: {', '.join(missing)}")

    download_url = (raw.get("download_url") or "").strip()
    if not download_url:
        raise ManifestError("manifest has no download_url (website did not presign the artifact)")

    try:
        file_size = int(payload["file_size"])
        embedding_dim = int(payload["embedding_dim"])
    except (TypeError, ValueError) as exc:
        raise ManifestError("manifest file_size/embedding_dim must be integers") from exc

    return Manifest(
        platform=str(payload["platform"]),
        collection=str(payload["collection"]),
        version=str(payload["version"]),
        file_key=str(payload["file_key"]),
        file_sha256=str(payload["file_sha256"]).lower(),
        file_size=file_size,
        embedding_model=str(payload["embedding_model"]),
        embedding_dim=embedding_dim,
        vector_distance=str(payload.get("vector_distance") or "Cosine"),
        created_at=str(payload.get("created_at") or ""),
        signature=(raw.get("signature") or "").strip() or None,
        download_url=download_url,
        download_expires_at=(raw.get("download_expires_at") or "").strip() or None,
        min_stack_version=(payload.get("min_stack_version") or "").strip() or None,
        min_gateway_version=(payload.get("min_gateway_version") or "").strip() or None,
        stack_release=(
            payload["stack_release"]
            if isinstance(payload.get("stack_release"), dict) else None
        ),
    )


def fetch_manifest(
    api_url: str,
    api_key: str | None,
    timeout: int = 30,
    session: requests.Session | None = None,
) -> dict:
    """GET the platform manifest from the knowledge API.

    With an API key this sends `Authorization: Bearer …` (registered mode,
    per-key weekly limit). Without one the request is anonymous — the website
    allows a weekly cap of anonymous pulls per client IP, which is what makes
    the first-run bootstrap work without registration.
    """
    s = session or requests
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        response = s.get(
            f"{api_url.rstrip('/')}/api/knowledge/manifest",
            headers=headers,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise ManifestFetchError(f"knowledge API unreachable: {exc}") from exc

    if response.status_code == 401:
        raise ManifestFetchError(
            "knowledge API rejected the request (401) — check KNOWLEDGE_API_KEY"
        )
    if response.status_code == 403:
        raise ManifestFetchError("knowledge API key revoked (403) — register again at the website")
    if response.status_code == 429:
        raise ManifestFetchError(
            "knowledge API rate limit reached (429) — anonymous pulls are capped "
            "per IP per week; automatic updates need a registered API key"
        )
    if response.status_code >= 400:
        raise ManifestFetchError(f"knowledge API error {response.status_code}")

    try:
        return response.json()
    except ValueError as exc:
        raise ManifestFetchError("knowledge API returned non-JSON body") from exc
