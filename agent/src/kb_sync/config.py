"""Agent configuration, loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import SUPPORTED_PLATFORMS

RECOVER_MODES = ("server", "agent")


class ConfigError(ValueError):
    """Raised when required environment configuration is missing or invalid."""


@dataclass(frozen=True)
class Config:
    platform: str
    knowledge_api_url: str
    knowledge_api_key: str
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


def _require(env: dict, name: str) -> str:
    value = (env.get(name) or "").strip()
    if not value:
        raise ConfigError(f"missing required environment variable {name}")
    return value


def load_config(env: dict | None = None) -> Config:
    env = dict(os.environ if env is None else env)

    platform = _require(env, "PLATFORM").lower()
    if platform not in SUPPORTED_PLATFORMS:
        raise ConfigError(
            f"PLATFORM must be one of {SUPPORTED_PLATFORMS}, got {platform!r}"
        )

    recover_mode = (env.get("RECOVER_MODE") or "server").strip().lower()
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

    verify_key = (env.get("MANIFEST_VERIFY_KEY") or "").strip() or None

    return Config(
        platform=platform,
        knowledge_api_url=_require(env, "KNOWLEDGE_API_URL").rstrip("/"),
        knowledge_api_key=_require(env, "KNOWLEDGE_API_KEY"),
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
    )
