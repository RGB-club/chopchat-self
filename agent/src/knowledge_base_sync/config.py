"""Agent configuration, loaded from environment variables."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import SUPPORTED_PLATFORMS

RECOVER_MODES = ("server", "agent")

logger = logging.getLogger(__name__)

# Registration is OPTIONAL: an empty/placeholder KNOWLEDGE_API_KEY runs the
# agent in anonymous bootstrap mode (one pull per process run, then idle — no
# automatic update cycle). Key shape: nak_<platform>_<48hex>; the .env.example
# placeholder ("…paste-your-key-here") is treated as unset.
_API_KEY_RE = re.compile(r"nak_[a-z]{2,6}_[0-9a-f]{48}")

# Ed25519 public keys the platform signs knowledge manifests with. Public by
# design (they only verify), so every stack checks signatures with zero setup:
# the first, anonymous pull works out of the box and nobody copies a key into
# .env. MANIFEST_VERIFY_KEY overrides; it takes a comma-separated list so a
# signing-key rotation can ship old + new key side by side.
BUILTIN_MANIFEST_VERIFY_KEYS = {
    # td: the original key, then the Cloud KMS key the hosted manifest signer
    # uses (from 2026-12). The original goes in a later release, once the
    # publisher signs only through KMS.
    "td": "19fc3c8d345609db660038636000c3c485ccf088905fb778026968ea472fcf94,"
          "2b2589481b3c30c7af10b7f4de1339151627797c0633b885259507a66ea8f526",
    "vvvv": "cfa6a52ff3343c3bc8cf405ce9a9215062efe7ffa494456c9c54551fe3cff0db",
}

# The managed-site account dashboard. There is no self-hosted dashboard, so a
# registered self-hoster (KNOWLEDGE_API_KEY set) is pointed at the product's
# website for credits, attribution and the self-host key. DASHBOARD_URL
# overrides; an empty value hides the OWUI banner the agent installs.
DEFAULT_DASHBOARD_URL = {
    "td": "https://chopchat.io",
    "vvvv": "https://vvvvibe.io",
}
_HEX_KEY_RE = re.compile(r"^[0-9a-fA-F]{64}$")

NO_KEY_MODE_MESSAGE = (
    "KNOWLEDGE_API_KEY not set — anonymous bootstrap mode: the first knowledge "
    "snapshot downloads without registration, but automatic updates stay OFF. "
    "Register a free account (Dashboard → self-host on the website) and paste "
    "the key into .env as KNOWLEDGE_API_KEY to get automatic weekly updates."
)


class ConfigError(ValueError):
    """Raised when required environment configuration is missing or invalid."""


@dataclass(frozen=True)
class Config:
    platform: str
    knowledge_api_url: str
    knowledge_api_key: str  # empty → anonymous bootstrap mode
    qdrant_url: str
    ollama_url: str
    embedding_model: str
    openwebui_url: str | None
    openwebui_admin_email: str | None
    openwebui_admin_password: str | None
    manifest_verify_key: str | None
    sync_interval_seconds: int
    sync_jitter_seconds: int
    state_dir: Path
    health_port: int
    recover_mode: str
    http_timeout: int
    # Base URL of the local knowledge gateway. The agent fetches the OWUI
    # retrieval filter from it (the exact filter that gateway was built
    # against) and configures the filter's valves with the same URL.
    knowledge_gateway_url: str
    # Managed-site account dashboard (base URL, no trailing slash). Empty
    # disables the account banner the agent installs into OWUI.
    dashboard_url: str
    # Managed inference follows the dashboard's per-key switch (inference.py):
    # on → the agent installs an OpenAI connection to the platform edge, off →
    # it removes it. MANAGED_INFERENCE_URL only overrides the edge address
    # (staging, a custom domain); "off" opts the stack out entirely.
    managed_inference_url: str = ""
    managed_inference_off: bool = False
    # How often the switch is checked between the weekly knowledge cycles.
    inference_check_seconds: int = 600
    # The stack's relay (local mode), as OWUI reaches it on the compose
    # network, and the key OWUI sends it: the chat window's connections ("This
    # PC") point there. Empty → not installed.
    relay_owui_url: str = ""
    relay_owui_key: str = ""

    @property
    def bootstrap_mode(self) -> bool:
        """True without an API key: one pull per run, then idle."""
        return not self.knowledge_api_key

    @property
    def no_key_hint(self) -> str:
        """The registration hint shown when running anonymously."""
        return NO_KEY_MODE_MESSAGE


def _require(env: dict, name: str) -> str:
    value = (env.get(name) or "").strip()
    if not value:
        raise ConfigError(f"missing required environment variable {name}")
    return value


def _education_api_key(env: dict) -> str:
    """KNOWLEDGE_API_KEY; empty when absent or still the placeholder."""
    key = (env.get("KNOWLEDGE_API_KEY") or "").strip()
    if not key:
        logger.warning(NO_KEY_MODE_MESSAGE)
        return ""
    if _API_KEY_RE.fullmatch(key):
        return key
    if "paste" in key:
        logger.warning(
            "KNOWLEDGE_API_KEY is still the .env.example placeholder — treating "
            "it as unset (anonymous bootstrap mode)."
        )
        return ""
    logger.warning(
        "KNOWLEDGE_API_KEY does not look like a nak_<platform>_<48hex> key — "
        "using it as-is rather than bootstrapping anonymously."
    )
    return key


def _relay_owui_key(env: dict) -> str:
    """RELAY_OWUI_KEY, or the first line of RELAY_OWUI_KEY_FILE (the stack's
    relay-key service writes one on first start, so nobody types it)."""
    key = (env.get("RELAY_OWUI_KEY") or "").strip()
    path = (env.get("RELAY_OWUI_KEY_FILE") or "").strip()
    if key or not path:
        return key
    try:
        return Path(path).read_text(encoding="utf-8").strip().splitlines()[0].strip()
    except (OSError, IndexError):
        logger.warning("RELAY_OWUI_KEY_FILE %s is missing or empty — the chat window's connections are not installed", path)
        return ""


def load_config(env: dict | None = None) -> Config:
    env = dict(os.environ if env is None else env)

    platform = _require(env, "PLATFORM").lower()
    if platform not in SUPPORTED_PLATFORMS:
        raise ConfigError(
            f"PLATFORM must be one of {SUPPORTED_PLATFORMS}, got {platform!r}"
        )

    recover_mode = (env.get("RECOVER_MODE") or "agent").strip().lower()
    if recover_mode not in RECOVER_MODES:
        raise ConfigError(
            f"RECOVER_MODE must be one of {RECOVER_MODES}, got {recover_mode!r}"
        )

    try:
        # Weekly by design: snapshots are published on a weekly cadence and
        # the knowledge API rate-limits pulls accordingly.
        sync_interval = int(env.get("SYNC_INTERVAL_SECONDS") or "604800")
    except ValueError as exc:
        raise ConfigError("SYNC_INTERVAL_SECONDS must be an integer") from exc
    if sync_interval < 60:
        raise ConfigError("SYNC_INTERVAL_SECONDS must be >= 60")

    try:
        sync_jitter = int(env.get("SYNC_JITTER_SECONDS") or "600")
    except ValueError as exc:
        raise ConfigError("SYNC_JITTER_SECONDS must be an integer") from exc

    try:
        health_port = int(env.get("HEALTH_PORT") or "8080")
    except ValueError as exc:
        raise ConfigError("HEALTH_PORT must be an integer") from exc

    try:
        timeout = int(env.get("HTTP_TIMEOUT_SECONDS") or "30")
    except ValueError as exc:
        raise ConfigError("HTTP_TIMEOUT_SECONDS must be an integer") from exc

    verify_key = (env.get("MANIFEST_VERIFY_KEY") or "").strip() or BUILTIN_MANIFEST_VERIFY_KEYS.get(platform)
    if not verify_key:
        raise ConfigError(f"no built-in manifest key for platform {platform!r} — set MANIFEST_VERIFY_KEY")
    for key in verify_key.split(","):
        if not _HEX_KEY_RE.match(key.strip()):
            raise ConfigError(
                "MANIFEST_VERIFY_KEY must be one or more 64-character hex Ed25519 "
                "public keys, comma-separated (leave it empty to use the built-in key)"
            )

    gateway_url = (env.get("KNOWLEDGE_GATEWAY_URL") or "http://knowledge-gateway:8001").rstrip("/")

    # Empty (compose passes "" when .env has none) → follow the dashboard with
    # the edge address the website names; "off" → never; a URL → that address.
    managed_inference_raw = (env.get("MANAGED_INFERENCE_URL") or "").strip()
    managed_inference_off = managed_inference_raw.lower() in ("off", "false", "0", "no", "none")
    managed_inference_url = "" if managed_inference_off else managed_inference_raw.rstrip("/")

    try:
        inference_check = int(env.get("INFERENCE_CHECK_SECONDS") or "600")
    except ValueError as exc:
        raise ConfigError("INFERENCE_CHECK_SECONDS must be an integer") from exc
    if inference_check < 60:
        raise ConfigError("INFERENCE_CHECK_SECONDS must be >= 60")

    # Unset → the platform's managed dashboard; set (even to "") → as given, so
    # an operator can point at a custom domain or blank the banner entirely.
    dashboard_env = env.get("DASHBOARD_URL")
    dashboard_url = (
        DEFAULT_DASHBOARD_URL.get(platform, "")
        if dashboard_env is None
        else dashboard_env.strip().rstrip("/")
    )

    return Config(
        platform=platform,
        knowledge_api_url=_require(env, "KNOWLEDGE_API_URL").rstrip("/"),
        knowledge_api_key=_education_api_key(env),
        qdrant_url=(env.get("QDRANT_URL") or "http://qdrant:6333").rstrip("/"),
        ollama_url=(env.get("OLLAMA_URL") or "http://ollama:11434").rstrip("/"),
        embedding_model=(env.get("KNOWLEDGE_EMBEDDING_MODEL") or "nomic-embed-text").strip(),
        openwebui_url=(env.get("OPENWEBUI_URL") or "").strip() or None,
        openwebui_admin_email=(env.get("OPENWEBUI_ADMIN_EMAIL") or "").strip() or None,
        openwebui_admin_password=(env.get("OPENWEBUI_ADMIN_PASSWORD") or "").strip() or None,
        manifest_verify_key=verify_key,
        sync_interval_seconds=sync_interval,
        sync_jitter_seconds=sync_jitter,
        state_dir=Path(env.get("STATE_DIR") or "/data"),
        health_port=health_port,
        recover_mode=recover_mode,
        http_timeout=timeout,
        knowledge_gateway_url=gateway_url,
        dashboard_url=dashboard_url,
        managed_inference_url=managed_inference_url,
        managed_inference_off=managed_inference_off,
        inference_check_seconds=inference_check,
        relay_owui_url=(env.get("RELAY_OWUI_URL") or "").strip().rstrip("/"),
        relay_owui_key=_relay_owui_key(env),
    )
