"""The account key's managed-inference setting, as the website reports it.

GET {KNOWLEDGE_API_URL}/api/knowledge/inference with the stack's account key
answers ``{"enabled": bool, "url": "https://inference.<domain>"}``: whether
the dashboard's per-key "managed inference" switch is on, and the public edge
to connect to. The agent installs or removes its Open WebUI connection from
that (sync.ensure_managed_inference), so the dashboard switch is the only
thing a self-hoster touches.

``None`` means "no answer": unreachable, an older website without the route,
or an unexpected reply. Callers keep what is installed in that case, so a
network blip never removes a working connection.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InferenceSetting:
    enabled: bool
    url: str


def fetch_inference_setting(
    api_url: str,
    api_key: str,
    timeout: int = 30,
    session: requests.Session | None = None,
) -> InferenceSetting | None:
    if not api_key:
        return None
    s = session or requests
    try:
        response = s.get(
            f"{api_url.rstrip('/')}/api/knowledge/inference",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        logger.debug("managed inference: setting unavailable (%s)", exc)
        return None
    if response.status_code in (401, 403):
        # Unknown or revoked key: nothing may use it, so nothing is installed.
        return InferenceSetting(enabled=False, url="")
    if response.status_code != 200:
        logger.debug("managed inference: setting unavailable (HTTP %s)", response.status_code)
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
        return None
    url = str(body.get("url") or "").strip().rstrip("/")
    if body["enabled"] and not url.startswith("https://"):
        return None  # never point chat at a non-TLS or empty address
    return InferenceSetting(enabled=body["enabled"], url=url)
