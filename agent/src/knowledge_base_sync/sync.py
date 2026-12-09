"""Synchronisation orchestrator — one cycle: manifest → verify → restore → swap → prune → OWUI."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import socket
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests

from . import __version__
from .config import Config
from .inference import fetch_inference_setting
from .manifest import Manifest, ManifestError, fetch_manifest, parse_manifest
from .ollama import OllamaError, OllamaAdmin
from .openwebui import OpenWebUIAdmin, OpenWebUIError
from .qdrant import QdrantAdmin, QdrantError
from .signing import verify_bytes_with_any_key, verify_with_any_key
from .stackgate import check_stack_compat, stack_update_hint
from .state import StateStore

logger = logging.getLogger(__name__)

FUNCTION_ID_BY_PLATFORM = {"td": "td_knowledge_attribution", "vvvv": "vvvv_knowledge_attribution"}
FUNCTION_NAME_BY_PLATFORM = {
    "td": "TD Knowledge Attribution",
    "vvvv": "vvvv Knowledge Attribution",
}
GREEN_WAIT_SECONDS = 1800


class SyncError(RuntimeError):
    """A cycle failed; the stack keeps serving the previously applied snapshot."""


@dataclass
class SyncResult:
    status: str  # "applied" | "up_to_date" | "no_change"
    detail: str = ""


class KnowledgeSynchronizer:
    def __init__(
        self,
        config: Config,
        state: StateStore,
        qdrant: QdrantAdmin,
        ollama: OllamaAdmin,
        openwebui: OpenWebUIAdmin | None = None,
        filter_content_provider=None,
    ):
        self.cfg = config
        self.state = state
        self.qdrant = qdrant
        self.ollama = ollama
        self.openwebui = openwebui
        self._filter_provider = filter_content_provider or GatewayFilterProvider(config)
        # Latest stack-release hint from the manifest (None when current) —
        # read by the main loop into the /healthz status snapshot.
        self._stack_update: dict | None = None

    # ── Public API ────────────────────────────────────────────────────────────

    @property
    def stack_update(self) -> dict | None:
        """The manifest's stack_release when this stack is behind it."""
        return self._stack_update

    def run_cycle(self) -> SyncResult:
        raw = fetch_manifest(
            api_url=self.cfg.knowledge_api_url,
            api_key=self.cfg.knowledge_api_key,
            timeout=self.cfg.http_timeout,
        )
        manifest = parse_and_verify(raw, verify_key=self.cfg.manifest_verify_key)

        if manifest.platform != self.cfg.platform:
            raise ManifestError(
                f"manifest platform {manifest.platform!r} != configured {self.cfg.platform!r}"
            )
        applied = self.state.applied_version
        if applied and manifest.version < applied:
            raise ManifestError(
                f"manifest rollback refused: {manifest.version!r} < applied {applied!r}"
            )
        if manifest.embedding_model != self.cfg.embedding_model:
            raise SyncError(
                f"embedding model mismatch: manifest {manifest.embedding_model!r} != "
                f"configured {self.cfg.embedding_model!r}. Update KNOWLEDGE_EMBEDDING_MODEL "
                "in .env (and RAG_EMBEDDING_MODEL accordingly) before applying this snapshot."
            )

        # informational only: never blocks, never auto-updates anything
        self._stack_update = stack_update_hint(__version__, manifest)
        if self._stack_update:
            logger.info(
                "stack update available: this stack runs knowledge-base-sync %s, latest is %s "
                "(%s) — update at your convenience: git pull && ./scripts/upgrade.sh",
                __version__, self._stack_update.get("latest"),
                self._stack_update.get("url") or "docs/upgrades.md",
            )

        if manifest.version == self.state.applied_version:
            # Model + filter converge on every cycle, not only on apply: if
            # the model pull (ollama-init or a previous cycle) ever failed,
            # the next weekly check repairs it with a cheap /api/tags call.
            self.ensure_embedding_model(manifest)
            self.converge_owui()
            return SyncResult("up_to_date", f"version {manifest.version} already applied")

        # Gate BEFORE anything is written: a stack that is too old for this
        # snapshot keeps serving the previous one and retries next cycle.
        self.check_stack_gate(manifest)

        logger.info("sync: new knowledge version %s (collection %s)",
                    manifest.version, manifest.collection)
        self.ensure_embedding_model(manifest)
        physical = self.restore(manifest)
        self.swap_alias(manifest.collection, physical)
        self.prune(manifest.collection, physical)
        self.state.save(applied_version=manifest.version, applied_collection=physical)
        self.converge_owui()
        logger.info("sync: applied %s → %s", manifest.version, physical)
        return SyncResult("applied", physical)

    def converge_owui(self) -> None:
        """Everything this agent sets up in Open WebUI: the retrieval filter
        and skills, the plugin window's connections, the account banner and
        the managed-inference connection. None of it needs the manifest, so
        the main loop also runs it when a cycle fails (an anonymous stack
        over its weekly manifest limit, chopchat.io unreachable): a fresh or
        updated stack still gets its filter and connections. Each step is
        best-effort; one failing never stops the others or the cycle."""
        for step in (self.ensure_functions, self.ensure_no_keyless_openai_default,
                     self.ensure_window_connections, self.ensure_account_banner,
                     self.ensure_managed_inference):
            try:
                step()
            except Exception:  # noqa: BLE001 — chat works without any one of them
                logger.exception("owui: %s failed (chat still works)", step.__name__)

    def ensure_no_keyless_openai_default(self) -> None:
        """Once per stack: drop the keyless api.openai.com connection Open WebUI
        seeds (openwebui.remove_keyless_openai_default). Remembered in the
        state file, so a keyless entry an admin adds back on purpose stays."""
        if self.openwebui is None or self.state.get("openai_default_checked"):
            return
        try:
            self.openwebui.remove_keyless_openai_default()
        except OpenWebUIError as exc:
            logger.warning("owui: could not check the default OpenAI connection (%s) — next cycle retries", exc)
            return
        self.state.save(openai_default_checked=True)

    def ensure_functions(self) -> None:
        if self.openwebui is None:
            return
        func_id = FUNCTION_ID_BY_PLATFORM[self.cfg.platform]
        try:
            content = self._filter_provider(self.cfg.platform)
        except Exception as exc:
            # Gateway unreachable (or not serving filters): keep whatever is
            # installed — the next weekly cycle (or a restart) retries.
            logger.warning(
                "owui: gateway could not serve the filter for %s (%s) — keeping "
                "the installed filter until the next cycle",
                func_id, exc,
            )
            return
        try:
            self.openwebui.upsert_filter(
                func_id=func_id,
                name=FUNCTION_NAME_BY_PLATFORM[self.cfg.platform],
                content=content,
                description=(
                    "Attribution + contributors chip for the pulled community knowledge base. "
                    "Installed and kept current by knowledge-base-sync from the knowledge gateway."
                ),
                valves=self._filter_valves(),
            )
        except OpenWebUIError as exc:
            logger.warning("owui: function upsert failed (chat still works): %s", exc)
        self.ensure_skills()

    def ensure_skills(self) -> None:
        """Install the platform skills the gateway bundles (best-effort).

        Skills are extra context for the model, not something chat depends
        on: any failure is logged and the next cycle retries."""
        fetch = getattr(self._filter_provider, "skills", None)
        if self.openwebui is None or fetch is None:
            return
        try:
            packages = fetch(self.cfg.platform)
        except Exception as exc:
            logger.warning("owui: gateway could not serve skills (%s) — next cycle retries", exc)
            return
        if packages:
            counts = self.openwebui.sync_skills(self.cfg.platform, packages)
            logger.info("owui: skills %s", ", ".join(f"{k} {v}" for k, v in counts.items() if v)
                        or "unchanged")

    def ensure_window_connections(self) -> None:
        """The plugin's chat window ("This PC": TDMCP, Files, Claude, the PC's
        own models) through the stack's relay. The gateway serves the
        connections hosted filter-sync writes (GET /v1/owui/window-connections,
        placeholders for the relay's address and key); this installs them.
        Skipped without RELAY_OWUI_URL/KEY; failures are logged, chat works."""
        if self.openwebui is None or not (self.cfg.relay_owui_url and self.cfg.relay_owui_key):
            return
        fetch = getattr(self._filter_provider, "window_connections", None)
        if fetch is None:
            return
        try:
            served = fetch()
        except Exception as exc:
            logger.warning("owui: gateway could not serve the window connections (%s) — next cycle retries", exc)
            return
        if not served:
            logger.info("owui: this gateway serves no window connections (older image)")
            return
        specs = _replace_placeholders(
            {k: served.get(k) for k in ("machines", "tool_servers", "openai", "tool_search_always_loaded",
                                         "retired_tool_servers")},
            {served["relay_placeholder"]: self.cfg.relay_owui_url, served["key_placeholder"]: self.cfg.relay_owui_key})
        try:
            result = self.openwebui.apply_window_connections(specs)
        except OpenWebUIError as exc:
            logger.warning("owui: window connections failed (chat still works): %s", exc)
            return
        logger.info("owui: window connections %s", ", ".join(f"{k} {v}" for k, v in result.items()))

    def ensure_account_banner(self) -> None:
        """Point self-hosters at the managed account dashboard.

        There is no self-hosted dashboard, so the banner always links to the
        managed site — and it is always shown when a dashboard URL is
        configured. A knowledge key marks the stack as one that belongs to an
        account holder (the wording says "open your dashboard"); without a key
        the visitor may still have an account (e.g. registered for
        attribution), so the banner stays and invites a sign-in instead of
        locking that user out. ``/dashboard`` shows the login itself when the
        visitor is signed out.
        """
        if self.openwebui is None:
            return
        try:
            self.openwebui.set_account_banner(
                self.cfg.dashboard_url or None,
                registered=bool(self.cfg.knowledge_api_key),
            )
        except OpenWebUIError as exc:
            logger.warning("owui: account banner failed (chat still works): %s", exc)

    def _wanted_inference_url(self) -> str | None:
        """The edge address chat should be connected to: "" = none, None = no
        answer (keep what is installed).

        The dashboard's per-key switch decides (inference.py); the address is
        the website's, or MANAGED_INFERENCE_URL when that overrides it. An
        older website without the route gives no answer: an explicit
        MANAGED_INFERENCE_URL then keeps working as before (installed).
        """
        if self.cfg.managed_inference_off or not self.cfg.knowledge_api_key:
            return ""
        setting = fetch_inference_setting(
            api_url=self.cfg.knowledge_api_url,
            api_key=self.cfg.knowledge_api_key,
            timeout=self.cfg.http_timeout,
        )
        if setting is None:
            return self.cfg.managed_inference_url or None
        if not setting.enabled:
            return ""
        return self.cfg.managed_inference_url or setting.url

    def ensure_managed_inference(self) -> None:
        """Keep chat's managed-inference connection in step with the dashboard.

        Switch on (for this stack's account key): an OpenAI connection to the
        platform edge is installed, authenticated with the account key. Switch
        off, MANAGED_INFERENCE_URL=off, or no key: the connection this agent
        installed is removed, so no dead connection and no account key stay
        behind in Open WebUI. Connections you made yourself are never
        touched. Runs every weekly cycle and every INFERENCE_CHECK_SECONDS in
        between. Best-effort: a failure leaves chat working on the stack's own
        models.
        """
        if self.openwebui is None:
            return
        wanted = self._wanted_inference_url()
        if wanted is None:
            return  # no answer from the website: leave things as they are
        installed = self.state.get("managed_inference_url") or ""
        if not wanted:
            # Also covers a connection installed before the URL was
            # remembered: it carries the stack's account key.
            self.openwebui.remove_managed_inference_connection(
                installed, self.cfg.knowledge_api_key
            )
            if installed:
                self.state.save(managed_inference_url="")
            return
        if installed and installed != wanted:
            self.openwebui.remove_managed_inference_connection(installed)
        try:
            self.openwebui.ensure_managed_inference_connection(
                wanted, self.cfg.knowledge_api_key
            )
            if installed != wanted:
                self.state.save(managed_inference_url=wanted)
        except OpenWebUIError as exc:
            logger.warning("owui: managed-inference connection failed: %s", exc)

    def _filter_valves(self) -> dict:
        """Valves the filter needs to talk to THIS stack.

        The gateway always answers, so the filter must point at it. The
        requery decision is on: it keeps acknowledgment-only turns from
        retrieving anything (and, on hosted, claiming a knowledge query).
        """
        return {
            "KNOWLEDGE_GATEWAY_URL": self.cfg.knowledge_gateway_url,
            "REQUERY_DECISION": "auto",
        }

    # ── Internals ─────────────────────────────────────────────────────────────

    def check_stack_gate(self, manifest: Manifest) -> None:
        """Refuse a new snapshot this stack is too old for (StackVersionError).

        Only runs on the apply path: an already-applied snapshot keeps serving
        on an old stack until the operator updates — the gate protects the
        exchange of versions, not the running one.
        """
        try:
            gateway_version = self._filter_provider.gateway_version(self.cfg.platform)
        except Exception as exc:  # noqa: BLE001 — unknown version never blocks
            logger.info("stack gate: gateway version unknown (%s) — skipping the gateway floor", exc)
            gateway_version = None
        check_stack_compat(
            agent_version=__version__,
            gateway_version=gateway_version,
            manifest=manifest,
        )

    def ensure_embedding_model(self, manifest: Manifest) -> None:
        try:
            already = self.ollama.ensure_model(manifest.embedding_model)
        except OllamaError as exc:
            raise SyncError(f"cannot verify local embedding model: {exc}") from exc
        if not already:
            logger.warning(
                "sync: pulled embedding model %s — first query after this may be slow",
                manifest.embedding_model,
            )

    def _physical_name(self, manifest: Manifest) -> str:
        return f"{manifest.collection}_v{manifest.safe_version}"

    def restore(self, manifest: Manifest) -> str:
        physical = self._physical_name(manifest)
        alias_targets = []
        try:
            alias_targets = self.qdrant.alias_targets(manifest.collection)
        except QdrantError:
            pass  # no alias yet — fresh install

        if physical == (alias_targets[0] if alias_targets else None):
            # Alias already points at this physical version: prior cycle finished.
            return physical

        if physical in self.qdrant.list_collections():
            # Leftover from a failed prior attempt — rebuild it.
            logger.warning("sync: removing leftover collection %s", physical)
            self.qdrant.delete_collection(physical)

        if self.cfg.recover_mode == "server":
            self._validate_download_url(manifest.download_url)
            self.qdrant.recover_from_url(physical, manifest.download_url)
        else:
            path = self._download_verified(manifest)
            try:
                with open(path, "rb") as fh:
                    self.qdrant.upload_snapshot(physical, fh, Path(path).name)
            finally:
                # A failed upload must not leave the ~0.5 GB file in the
                # container for every retry.
                Path(path).unlink(missing_ok=True)

        self.qdrant.wait_collection_green(physical, timeout_s=GREEN_WAIT_SECONDS)
        return physical

    def _validate_download_url(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise SyncError("snapshot URL must be https with a host")
        host = parsed.hostname.lower()

        allowed = [
            h.strip().lower()
            for h in (os.environ.get("KNOWLEDGE_DOWNLOAD_HOSTS") or "").split(",")
            if h.strip()
        ]
        if allowed and host not in allowed:
            raise SyncError(f"snapshot host {host!r} is not in KNOWLEDGE_DOWNLOAD_HOSTS")

        if not allowed:
            # No allowlist configured: refuse literal/private targets so the
            # signed URL cannot be aimed at the Docker network or cloud metadata.
            try:
                infos = socket.getaddrinfo(host, parsed.port or 443, proto=socket.IPPROTO_TCP)
            except OSError as exc:
                raise SyncError(f"cannot resolve snapshot host {host!r}: {exc}") from exc
            for info in infos:
                ip = ipaddress.ip_address(info[4][0])
                if (ip.is_private or ip.is_loopback or ip.is_link_local
                        or ip.is_multicast or ip.is_reserved):
                    raise SyncError(
                        f"snapshot host {host!r} resolves to a private address; "
                        "set KNOWLEDGE_DOWNLOAD_HOSTS if this is intentional"
                    )

    def _download_verified(self, manifest: Manifest) -> str:
        self._validate_download_url(manifest.download_url)
        logger.info("sync: downloading snapshot (%s bytes)…", manifest.file_size)
        tmp = tempfile.NamedTemporaryFile(prefix="kb_snapshot_", suffix=".snapshot", delete=False)
        hasher = hashlib.sha256()
        downloaded = 0
        max_bytes = max(int(manifest.file_size), 0) + 1
        try:
            with requests.get(
                manifest.download_url,
                stream=True,
                timeout=self.cfg.http_timeout,
                allow_redirects=False,
            ) as response:
                if 300 <= response.status_code < 400:
                    raise SyncError("snapshot URL redirected — refusing cross-host download")
                response.raise_for_status()
                declared = response.headers.get("Content-Length")
                if declared and int(declared) > max_bytes:
                    raise SyncError("snapshot Content-Length exceeds the signed size")
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > max_bytes:
                        raise SyncError("snapshot exceeds the signed file_size — aborting")
                    hasher.update(chunk)
                    tmp.write(chunk)
            tmp.close()
        except (requests.RequestException, ValueError) as exc:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise SyncError(f"snapshot download failed: {exc}") from exc
        except SyncError:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise

        if not manifest.file_sha256 or hasher.hexdigest() != manifest.file_sha256:
            Path(tmp.name).unlink(missing_ok=True)
            raise SyncError("snapshot sha256 mismatch — refusing to install")
        logger.info("sync: snapshot verified (%d bytes)", downloaded)
        return tmp.name

    def swap_alias(self, collection: str, physical: str) -> None:
        try:
            self.qdrant.point_alias_to(collection, physical)
        except QdrantError as exc:
            if collection in self.qdrant.list_collections():
                # A REAL collection occupies the alias name (e.g. data seeded
                # before the agent's first run). Replace it: brief retrieval
                # gap, once.
                logger.warning(
                    "sync: %s exists as a real collection — replacing it with "
                    "the snapshot alias", collection,
                )
                self.qdrant.delete_collection(collection)
                self.qdrant.point_alias_to(collection, physical)
            else:
                raise SyncError(f"alias swap failed: {exc}") from exc

    def prune(self, collection: str, keep: str) -> None:
        try:
            deleted = self.qdrant.prune_collection_prefix(f"{collection}_v", keep={keep})
            if deleted:
                logger.info("sync: pruned old snapshots: %s", ", ".join(deleted))
        except QdrantError as exc:
            logger.warning("sync: prune failed (non-fatal): %s", exc)

    # ── Filter source ──────────────────────────────────────────────────────────


def _replace_placeholders(value, mapping: dict):
    """Replace placeholder substrings in every string of a JSON-like value."""
    if isinstance(value, str):
        for old, new in mapping.items():
            value = value.replace(old, new)
        return value
    if isinstance(value, list):
        return [_replace_placeholders(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: _replace_placeholders(v, mapping) for k, v in value.items()}
    return value


class GatewayFilterProvider:
    """Fetch the OWUI filter from the knowledge gateway.

    The gateway serves the exact filter it was built against
    (``GET /v1/filters/{func_id}``), so the retrieval filter and the retrieval
    service can never disagree — one artifact for hosted and self-host.  The
    response carries version + sha256 headers; both are logged so an operator
    can see what is installed in chat.  ``X-Gateway-Version`` (the gateway
    image's own version) is probed separately by the stack gate.
    """

    def __init__(self, config):
        self.cfg = config

    def __call__(self, platform: str) -> str:
        source, version, digest, _gw_version = self._fetch(platform)
        return source

    def gateway_version(self, platform: str) -> str | None:
        """The gateway image version from X-Gateway-Version, None if unknown.

        Unknown is a normal state (older gateway without the header, filters
        auth-protected, gateway briefly down) and never blocks a sync — only
        an explicitly older version does.
        """
        try:
            _source, _version, _digest, gw_version = self._fetch(platform)
        except Exception:
            return None
        return gw_version or None

    def window_connections(self) -> dict | None:
        """GET /v1/owui/window-connections; None when the gateway image
        predates it (404)."""
        url = f"{self.cfg.knowledge_gateway_url}/v1/owui/window-connections"
        response = requests.get(url, timeout=self.cfg.http_timeout)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def skills(self, platform: str) -> list[dict]:
        """Skill packages from ``GET /v1/skills/{platform}``; [] when the
        gateway image predates skills or bundles none for this platform."""
        url = f"{self.cfg.knowledge_gateway_url}/v1/skills/{platform}"
        response = requests.get(url, timeout=self.cfg.http_timeout)
        if response.status_code == 404:
            return []
        response.raise_for_status()
        return list((response.json() or {}).get("skills") or [])

    def _fetch(self, platform: str) -> tuple[str, str, str, str | None]:
        func_id = FUNCTION_ID_BY_PLATFORM.get(platform)
        if not func_id:
            raise KeyError(f"unsupported platform {platform!r}")
        url = f"{self.cfg.knowledge_gateway_url}/v1/filters/{func_id}"
        try:
            response = requests.get(url, timeout=self.cfg.http_timeout)
        except requests.RequestException as exc:
            raise RuntimeError(f"gateway unreachable at {url}: {exc}") from exc
        if response.status_code == 404:
            raise RuntimeError(
                f"gateway serves no filter {func_id!r} — is the right image running?"
            )
        if response.status_code in (401, 403):
            raise RuntimeError(
                f"gateway requires an API key for {func_id!r} — set "
                "KNOWLEDGE_API_KEY (the gateway's own key) or open it with "
                "KNOWLEDGE_ALLOW_ANONYMOUS=1"
            )
        response.raise_for_status()
        source = response.text
        served_sha = response.headers.get("X-Filter-Sha256")
        if served_sha:
            local_sha = hashlib.sha256(source.encode("utf-8")).hexdigest()
            if local_sha != served_sha:
                raise RuntimeError(
                    "filter checksum mismatch from the gateway — refusing to install"
                )
        # Optional: when this stack is told which key to trust, refuse an unsigned
        # or wrongly signed filter. Off by default — the local gateway is the same
        # cosign-signed image; set FILTER_BUNDLE_PUBLIC_KEY to turn it on.
        public_key = (os.environ.get("FILTER_BUNDLE_PUBLIC_KEY") or "").strip()
        if public_key and not verify_bytes_with_any_key(
            source.encode("utf-8"),
            response.headers.get("X-Filter-Signature", ""),
            public_key,
        ):
            raise RuntimeError(
                "filter signature missing or invalid — refusing to install"
            )
        logger.info(
            "owui: filter %s v%s (sha256 %s…, gateway %s) from the gateway",
            func_id, response.headers.get("X-Filter-Version", "?"),
            (served_sha or "n/a")[:12],
            response.headers.get("X-Gateway-Version", "?"),
        )
        return (
            source,
            response.headers.get("X-Filter-Version", ""),
            served_sha or "",
            response.headers.get("X-Gateway-Version"),
        )


def parse_and_verify(raw: dict, verify_key: str | None) -> Manifest:
    manifest = parse_manifest(raw)
    if not verify_key:
        raise ManifestError(
            "MANIFEST_VERIFY_KEY is not configured — refusing unsigned knowledge"
        )
    if manifest.signature is None:
        raise ManifestError(
            "manifest is unsigned — refusing to install an unverified snapshot"
        )
    if not verify_with_any_key(raw["payload"], manifest.signature, verify_key):
        raise ManifestError("manifest signature verification FAILED — keeping current snapshot")
    logger.info("sync: manifest signature verified")
    return manifest
