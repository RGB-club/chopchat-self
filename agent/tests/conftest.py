"""Shared fakes for knowledge-base-sync tests — no network, no Docker required."""

from __future__ import annotations

import base64
import pytest

from nacl.signing import SigningKey

from knowledge_base_sync.config import Config
from knowledge_base_sync.qdrant import QdrantError

_TEST_SIGNING = SigningKey.generate()
TEST_VERIFY_KEY = _TEST_SIGNING.verify_key.encode().hex()


@pytest.fixture(autouse=True)
def _no_inference_setting(monkeypatch):
    """No network: the website's managed-inference answer defaults to "none"
    (tests that need one patch it again)."""
    monkeypatch.setattr("knowledge_base_sync.sync.fetch_inference_setting",
                        lambda **kwargs: None, raising=True)


def make_config(tmp_path, **overrides) -> Config:
    defaults = dict(
        platform="td",
        knowledge_api_url="https://knowledge.example",
        knowledge_api_key="nak_td_test",
        qdrant_url="http://qdrant:6333",
        ollama_url="http://ollama:11434",
        embedding_model="nomic-embed-text",
        openwebui_url=None,
        openwebui_admin_email=None,
        openwebui_admin_password=None,
        manifest_verify_key=TEST_VERIFY_KEY,
        sync_interval_seconds=604800,
        sync_jitter_seconds=0,
        state_dir=tmp_path,
        health_port=0,
        recover_mode="server",
        http_timeout=5,
        knowledge_gateway_url="http://knowledge-gateway:8001",
        dashboard_url="https://chopchat.io",
    )
    defaults.update(overrides)
    return Config(**defaults)


class FakeQdrant:
    """In-memory stand-in for QdrantAdmin."""

    def __init__(self, real_collections=(), fail_alias_once=False):
        self.collections = set(real_collections)
        self.aliases: dict[str, str] = {}
        self.deleted: list[str] = []
        self.recovered: list[tuple[str, str]] = []
        self.uploaded: list[str] = []
        self.fail_alias_once = fail_alias_once
        self._alias_fails_remaining = 1 if fail_alias_once else 0

    def list_collections(self):
        return sorted(self.collections)

    def collection_exists(self, name):
        return name in self.collections

    def get_collection_status(self, name):
        return "green" if name in self.collections else None

    def wait_collection_green(self, name, timeout_s=10, poll_s=0.0):
        assert name in self.collections, f"{name} was never created"

    def recover_from_url(self, collection, url):
        self.recovered.append((collection, url))
        self.collections.add(collection)

    def upload_snapshot(self, collection, fileobj, filename):
        self.uploaded.append(collection)
        self.collections.add(collection)

    def delete_collection(self, name):
        self.deleted.append(name)
        self.collections.discard(name)

    def prune_collection_prefix(self, prefix, keep):
        keep = set(keep)
        doomed = [c for c in self.collections if c.startswith(prefix) and c not in keep]
        for name in doomed:
            self.delete_collection(name)
        return doomed

    def alias_targets(self, alias):
        return [self.aliases[alias]] if alias in self.aliases else []

    def point_alias_to(self, alias, collection):
        if self._alias_fails_remaining and collection not in self.collections:
            self._alias_fails_remaining -= 1
            raise QdrantError("alias creation failed")
        if alias not in self.aliases and alias in self.collections:
            raise QdrantError(f"alias name conflicts with existing collection {alias}")
        self.aliases[alias] = collection
        self.collections.add(collection)


class FakeOllama:
    def __init__(self, installed=()):
        self.installed = set(installed)
        self.pulled: list[str] = []

    def ensure_model(self, model):
        if model in self.installed:
            return True
        self.pulled.append(model)
        self.installed.add(model)
        return False


class FakeOpenWebUI:
    def __init__(self):
        self.functions: dict[str, dict] = {}
        self.valves: dict[str, dict] = {}
        self.account_banner: str | None = None
        self.account_banner_registered: bool | None = None
        self.managed: tuple | None = None
        self.managed_removed: tuple | None = None

    def get_function(self, func_id):
        return self.functions.get(func_id)

    def upsert_filter(self, func_id, name, content, description="", valves=None):
        created = func_id not in self.functions
        self.functions[func_id] = {
            "id": func_id, "name": name, "content": content,
            "is_global": True,
        }
        if valves:
            self.set_valves(func_id, valves)
        return created

    def sync_skills(self, platform, packages):
        self.skills = {"platform": platform, "ids": [p["id"] for p in packages]}
        return {"created": len(packages)}

    def set_valves(self, func_id, valves):
        self.valves[func_id] = dict(valves)

    def ensure_managed_inference_connection(self, base_url, api_key):
        self.managed = (base_url, api_key)
        return True

    def remove_keyless_openai_default(self):
        self.openai_default_checks = getattr(self, "openai_default_checks", 0) + 1
        return True

    def remove_managed_inference_connection(self, base_url="", api_key=""):
        self.managed_removed = (base_url, api_key)
        self.managed = None
        return True

    def set_account_banner(self, dashboard_url, registered=True):
        self.account_banner = dashboard_url
        self.account_banner_registered = registered
        return True


def make_manifest_payload(**overrides) -> dict:
    payload = {
        "platform": "td",
        "collection": "td_knowledge",
        "version": "2026-09-06T04:00:00Z",
        "file_key": "knowledge/td/snapshots/td_knowledge_20260906T040000Z.snapshot",
        "file_sha256": "a" * 64,
        "file_size": 1024,
        "embedding_model": "nomic-embed-text",
        "embedding_dim": 768,
        "vector_distance": "Cosine",
        "created_at": "2026-09-06T04:05:00Z",
    }
    payload.update(overrides)
    return payload


def make_manifest_raw(payload=None, signature=None, **payload_overrides) -> dict:
    payload = payload or make_manifest_payload(**payload_overrides)
    if signature is None:
        signature = sign_payload(payload, _TEST_SIGNING.encode().hex())
    raw = {
        "payload": payload,
        "download_url": "https://bucket.example/presigned-get",
        "download_expires_at": "2026-09-06T04:35:00Z",
        "signature": signature,
    }
    return raw


def sign_payload(payload: dict, signing_key_hex: str) -> str:
    from knowledge_base_sync.signing import canonical_payload_bytes
    from nacl.signing import SigningKey

    key = SigningKey(bytes.fromhex(signing_key_hex))
    return base64.b64encode(key.sign(canonical_payload_bytes(payload)).signature).decode()


@pytest.fixture(autouse=True)
def _allow_test_download_host(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_DOWNLOAD_HOSTS", "bucket.example")
    yield


@pytest.fixture()
def keypair() -> tuple[str, str]:
    """(public_hex, signing_hex)"""
    from nacl.signing import SigningKey

    signing = SigningKey.generate()
    return signing.verify_key.encode().hex(), signing.encode().hex()
