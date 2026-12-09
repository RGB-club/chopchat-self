"""Entrypoint: python -m knowledge_base_sync"""

from __future__ import annotations

import logging
import random
import signal
import sys
import time

from . import __version__
from .config import Config, ConfigError, load_config
from .health import HealthServer, StatusTracker
from .manifest import ManifestFetchError, ManifestError
from .ollama import OllamaAdmin
from .openwebui import OpenWebUIAdmin
from .qdrant import QdrantAdmin
from .state import StateStore
from .sync import KnowledgeSynchronizer, SyncError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
logger = logging.getLogger("knowledge_base_sync")

# Retry policy for a failed cycle: quick backoff so first-run failures
# (services still booting) don't wait a full interval. After MAX_QUICK_RETRIES
# consecutive failures, fall back to the regular interval.
QUICK_DELAYS = (30, 60, 120, 300, 900)
MAX_QUICK_RETRIES = len(QUICK_DELAYS)

# Bootstrap mode (no KNOWLEDGE_API_KEY): after the one anonymous pull the
# agent idles — updates must be registered for (key in .env) or come as a
# manual `docker compose restart knowledge-base-sync`, which runs exactly one check.
BOOTSTRAP_IDLE_SECONDS = 86400
BOOTSTRAP_REMINDER_SECONDS = 86400  # re-log the registration hint once a day


def build_synchronizer(cfg: Config, state: StateStore) -> KnowledgeSynchronizer:
    qdrant = QdrantAdmin(cfg.qdrant_url, timeout=cfg.http_timeout)
    ollama = OllamaAdmin(cfg.ollama_url, timeout=cfg.http_timeout)
    openwebui = None
    if cfg.openwebui_url and cfg.openwebui_admin_email and cfg.openwebui_admin_password:
        openwebui = OpenWebUIAdmin(
            base_url=cfg.openwebui_url,
            email=cfg.openwebui_admin_email,
            password=cfg.openwebui_admin_password,
            timeout=cfg.http_timeout,
            ready_timeout=600,
        )
    else:
        logger.info(
            "owui: admin credentials not configured — install the attribution filter "
            "manually via Admin → Functions (see docs/telemetry.md)"
        )
    return KnowledgeSynchronizer(cfg, state, qdrant, ollama, openwebui)


def check_managed_inference(sync: KnowledgeSynchronizer) -> None:
    """One between-cycles check of the managed-inference switch; never raises."""
    try:
        sync.ensure_managed_inference()
    except Exception:  # noqa: BLE001 — the knowledge loop must keep running
        logger.exception("managed inference check failed")


def converge_owui(sync: KnowledgeSynchronizer) -> None:
    """The Open WebUI setup outside a cycle; never raises."""
    try:
        sync.converge_owui()
    except Exception:  # noqa: BLE001 — the knowledge loop must keep running
        logger.exception("owui setup failed")


def next_delay(consecutive_failures: int, cfg: Config, idle: bool = False) -> float:
    if idle:
        return float(BOOTSTRAP_IDLE_SECONDS)
    if consecutive_failures == 0:
        return float(cfg.sync_interval_seconds + random.uniform(0, cfg.sync_jitter_seconds))
    if consecutive_failures <= MAX_QUICK_RETRIES:
        return float(QUICK_DELAYS[consecutive_failures - 1])
    return float(cfg.sync_interval_seconds + random.uniform(0, cfg.sync_jitter_seconds))


def main() -> int:
    logger.info("knowledge-base-sync %s starting", __version__)
    try:
        cfg = load_config()
    except ConfigError as exc:
        logger.error("configuration error: %s", exc)
        return 2

    state = StateStore(cfg.state_dir)
    status = StatusTracker(agent_version=__version__)
    health = HealthServer(status, cfg.health_port)
    health.start()

    sync = build_synchronizer(cfg, state)
    stopping = False

    # Anonymous bootstrap: exactly one pull per process run; restarts of the
    # container are the documented manual "check for updates" action.
    bootstrap_pending = cfg.bootstrap_mode
    if bootstrap_pending:
        logger.info(
            "bootstrapping anonymously (no KNOWLEDGE_API_KEY) — automatic "
            "updates need a free account key in .env"
        )

    def _stop(signum, _frame):
        nonlocal stopping
        stopping = True
        logger.info("received signal %s — shutting down", signum)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    failures = 0
    idle_bootstrap = False
    idle_remaining = 0
    while not stopping:
        if idle_bootstrap:
            idle_remaining = max(0, idle_remaining - BOOTSTRAP_IDLE_SECONDS)
            if idle_remaining <= 0:
                logger.info("bootstrap reminder: %s", cfg.no_key_hint)
            # Daily, without the manifest (no anonymous pull is spent): repairs
            # a filter or connection that could not be installed at start.
            converge_owui(sync)
        elif bootstrap_pending:
            try:
                result = sync.run_cycle()
                failures = 0
                bootstrap_pending = False
                idle_bootstrap = True
                idle_remaining = BOOTSTRAP_REMINDER_SECONDS
                status.update(status=result.status, applied_version=state.applied_version,
                              stack_update=sync.stack_update,
                              waiting_for_api_key=True,
                              last_check=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              last_error=None)
                logger.info("cycle result: %s %s", result.status, result.detail)
                logger.info(
                    "bootstrap complete — knowledge base is current (version %s). "
                    "%s Manual update check: docker compose restart knowledge-base-sync",
                    state.applied_version, cfg.no_key_hint,
                )
            except (ManifestFetchError, ManifestError, SyncError) as exc:
                failures += 1
                status.update(status="error", last_error=str(exc),
                              last_check=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                logger.error("bootstrap cycle failed (attempt %d): %s", failures, exc)
            except Exception as exc:  # noqa: BLE001 — keep the loop alive no matter what
                failures += 1
                status.update(status="error", last_error=f"unexpected: {exc}")
                logger.exception("bootstrap cycle crashed (attempt %d)", failures)
        else:
            try:
                result = sync.run_cycle()
                failures = 0
                status.update(status=result.status, applied_version=state.applied_version,
                              stack_update=sync.stack_update,
                              last_check=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              last_error=None)
                logger.info("cycle result: %s %s", result.status, result.detail)
            except (ManifestFetchError, ManifestError, SyncError) as exc:
                failures += 1
                status.update(status="error", last_error=str(exc),
                              last_check=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                logger.error("cycle failed (attempt %d): %s", failures, exc)
            except Exception as exc:  # noqa: BLE001 — keep the loop alive no matter what
                failures += 1
                status.update(status="error", last_error=f"unexpected: {exc}")
                logger.exception("cycle crashed (attempt %d)", failures)

        if failures and not stopping:
            # The cycle failed before (or while) setting up Open WebUI. That
            # setup needs no manifest: a stack over its anonymous limit, or
            # with chopchat.io unreachable, still gets its filter and the
            # plugin window's connections.
            converge_owui(sync)

        delay = next_delay(failures, cfg, idle=idle_bootstrap)
        logger.info("next cycle in %.0fs", delay)
        # Interruptible sleep. A registered stack also follows the dashboard's
        # managed-inference switch in between (every INFERENCE_CHECK_SECONDS),
        # so turning it on or off takes minutes, not a week.
        follow_inference = bool(cfg.knowledge_api_key) and not cfg.managed_inference_off
        for elapsed in range(1, int(delay) + 1):
            if stopping:
                break
            time.sleep(1)
            if follow_inference and elapsed % cfg.inference_check_seconds == 0:
                check_managed_inference(sync)

    health.stop()
    logger.info("knowledge-base-sync stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
