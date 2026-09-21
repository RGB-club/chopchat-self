"""Synchronisation orchestrator — one cycle: manifest → verify → restore → swap → prune → OWUI."""

from __future__ import annotations

import hashlib
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path

import requests

from .config import Config
from .manifest import Manifest, ManifestError, fetch_manifest, parse_manifest
from .ollama import OllamaError, OllamaAdmin
from .openwebui import OpenWebUIAdmin, OpenWebUIError
from .qdrant import QdrantAdmin, QdrantError
from .signing import verify_manifest_signature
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
        self._filter_provider = filter_content_provider or self._bundled_filter_content

    # ── Public API ────────────────────────────────────────────────────────────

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
        if manifest.embedding_model != self.cfg.embedding_model:
            raise SyncError(
                f"embedding model mismatch: manifest {manifest.embedding_model!r} != "
                f"configured {self.cfg.embedding_model!r}. Update KNOWLEDGE_EMBEDDING_MODEL "
                "in .env (and RAG_EMBEDDING_MODEL accordingly) before applying this snapshot."
            )

        if manifest.version == self.state.applied_version:
            self.ensure_functions()
            return SyncResult("up_to_date", f"version {manifest.version} already applied")

        logger.info("sync: new knowledge version %s (collection %s)",
                    manifest.version, manifest.collection)
        self.ensure_embedding_model(manifest)
        physical = self.restore(manifest)
        self.swap_alias(manifest.collection, physical)
        self.prune(manifest.collection, physical)
        self.ensure_functions()

        self.state.save(applied_version=manifest.version, applied_collection=physical)
        logger.info("sync: applied %s → %s", manifest.version, physical)
        return SyncResult("applied", physical)

    def ensure_functions(self) -> None:
        if self.openwebui is None:
            return
        func_id = FUNCTION_ID_BY_PLATFORM[self.cfg.platform]
        content = self._filter_provider(self.cfg.platform)
        if not content:
            logger.warning("owui: no bundled filter for platform %r — skipping", self.cfg.platform)
            return
        try:
            self.openwebui.upsert_filter(
                func_id=func_id,
                name=FUNCTION_NAME_BY_PLATFORM[self.cfg.platform],
                content=content,
                description=(
                    "Attribution + contributors chip for the pulled community knowledge base. "
                    "Installed and kept current by kb-sync."
                ),
            )
        except OpenWebUIError as exc:
            logger.warning("owui: function upsert failed (chat still works): %s", exc)

    # ── Internals ─────────────────────────────────────────────────────────────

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
            self.qdrant.recover_from_url(physical, manifest.download_url)
        else:
            path = self._download_verified(manifest)
            with open(path, "rb") as fh:
                self.qdrant.upload_snapshot(physical, fh, Path(path).name)
            Path(path).unlink(missing_ok=True)

        self.qdrant.wait_collection_green(physical, timeout_s=GREEN_WAIT_SECONDS)
        return physical

    def _download_verified(self, manifest: Manifest) -> str:
        logger.info("sync: downloading snapshot (%s bytes)…", manifest.file_size)
        tmp = tempfile.NamedTemporaryFile(prefix="kb_snapshot_", suffix=".snapshot", delete=False)
        hasher = hashlib.sha256()
        downloaded = 0
        try:
            with requests.get(manifest.download_url, stream=True,
                              timeout=self.cfg.http_timeout) as response:
                response.raise_for_status()
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    tmp.write(chunk)
            tmp.close()
        except requests.RequestException as exc:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise SyncError(f"snapshot download failed: {exc}") from exc

        if manifest.file_sha256 and hasher.hexdigest() != manifest.file_sha256:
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

    @staticmethod
    def _bundled_filter_content(platform: str) -> str:
        path = Path(__file__).parent / "filters" / f"{platform}_knowledge_retrieval_filter.py"
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""


def parse_and_verify(raw: dict, verify_key: str | None) -> Manifest:
    manifest = parse_manifest(raw)
    if manifest.signature is None:
        if verify_key:
            raise ManifestError("manifest is unsigned but MANIFEST_VERIFY_KEY is set — refusing")
        logger.warning(
            "sync: manifest is UNSIGNED and MANIFEST_VERIFY_KEY is not set — "
            "accepting without integrity check. Set MANIFEST_VERIFY_KEY in .env."
        )
        return manifest
    if not verify_key:
        logger.warning(
            "sync: manifest is signed but MANIFEST_VERIFY_KEY is not set — "
            "signature NOT verified. Set MANIFEST_VERIFY_KEY in .env."
        )
        return manifest
    if not verify_manifest_signature(raw["payload"], manifest.signature, verify_key):
        raise ManifestError("manifest signature verification FAILED — keeping current snapshot")
    logger.info("sync: manifest signature verified")
    return manifest
