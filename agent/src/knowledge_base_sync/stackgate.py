"""Stack compatibility gate + update-available signal.

The signed knowledge manifest may carry optional stack requirements:

    "min_stack_version":   "0.3.0",   # lowest knowledge-base-sync allowed to apply this snapshot
    "min_gateway_version": "0.1.2",   # lowest knowledge-gateway image allowed
    "stack_release":       {"latest": "0.4.0", "url": "https://github.com/…/releases"}

Before a NEW snapshot is applied, the agent compares these against its own
``__version__`` and against the gateway version the gateway reports in the
``X-Gateway-Version`` header of ``GET /v1/filters/{id}``.  Too old → the cycle
raises :class:`StackVersionError` (a ``ManifestError``): nothing is touched,
the previously applied snapshot keeps serving, and the next cycle retries.
The version, not a human outage, is what stops a broken stack exchange.

``stack_release.latest`` is purely informational — a self-host stack never
auto-updates.  Running behind it logs one line per cycle (weekly cadence) and
surfaces ``stack_update`` in the /healthz snapshot.

Version parsing is deliberately small: ``v``-prefix optional, dotted numerics,
patch tail ignored, missing parts = 0 — "0.2" == "0.2.0" == (0, 2, 0).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .manifest import Manifest, ManifestError

_VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+)*)")

UPDATE_COMMAND = "git pull && ./scripts/upgrade.sh"


def parse_version(text: str | None) -> Optional[tuple[int, ...]]:
    """'v0.11.3' → (0, 11, 3); '0.2' → (0, 2, 0); None when unparseable."""
    if not text:
        return None
    match = _VERSION_RE.match(str(text).strip())
    if not match:
        return None
    parts = [int(p) for p in match.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_outdated(version: str | None, minimum: str | None) -> bool:
    """True when `version` is parseable and strictly older than `minimum`."""
    have, need = parse_version(version), parse_version(minimum)
    if have is None or need is None:
        return False  # unparseable/absent never blocks
    return have < need


class StackVersionError(ManifestError):
    """The stack is too old for the published snapshot; it keeps the old one."""


def _upgrade_message(what: str, have: str, required: str, release_url: str) -> str:
    return (
        f"{what} too old for the new knowledge snapshot: running {have}, "
        f"need >= {required}. Update the self-host stack first: {UPDATE_COMMAND} "
        f"(details + rollback: docs/upgrades.md"
        + (f", releases: {release_url}" if release_url else "")
        + "). The previously applied snapshot keeps serving meanwhile."
    )


def check_stack_compat(
    *,
    agent_version: str,
    gateway_version: str | None,
    manifest: Manifest,
) -> None:
    """Raise StackVersionError when this stack may not apply the snapshot."""
    if manifest.min_stack_version and is_outdated(agent_version, manifest.min_stack_version):
        raise StackVersionError(_upgrade_message(
            "knowledge-base-sync", agent_version or "unknown",
            manifest.min_stack_version, manifest.release_url,
        ))
    if manifest.min_gateway_version:
        if gateway_version is None:
            # Unknown (auth-protected filters, older gateway): do not block.
            return
        if is_outdated(gateway_version, manifest.min_gateway_version):
            raise StackVersionError(_upgrade_message(
                "knowledge-gateway", gateway_version,
                manifest.min_gateway_version, manifest.release_url,
            ))


def stack_update_hint(agent_version: str, manifest: Manifest) -> Optional[dict]:
    """The manifest's stack_release when the agent is behind it, else None."""
    if not manifest.stack_release:
        return None
    latest = manifest.stack_release.get("latest") or ""
    if latest and is_outdated(agent_version, latest):
        return dict(manifest.stack_release)
    return None
