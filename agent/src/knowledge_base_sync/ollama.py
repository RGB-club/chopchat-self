"""Ollama helper — keep the local embedding model pinned to the manifest."""

from __future__ import annotations

import json
import logging

import requests

logger = logging.getLogger(__name__)


class OllamaError(RuntimeError):
    pass


class OllamaAdmin:
    def __init__(self, base_url: str, timeout: int = 30, session: requests.Session | None = None):
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._session = session or requests.Session()

    def list_models(self) -> list[str]:
        try:
            r = self._session.get(f"{self._base}/api/tags", timeout=self._timeout)
            r.raise_for_status()
        except requests.RequestException as exc:
            raise OllamaError(f"ollama unreachable: {exc}") from exc
        return [m.get("name", "") for m in r.json().get("models", [])]

    @staticmethod
    def _matches(installed: list[str], model: str) -> bool:
        if model in installed:
            return True
        # untagged name matches the :latest tag
        if ":" not in model:
            return f"{model}:latest" in installed
        return False

    def ensure_model(self, model: str) -> bool:
        """True if the model was already present, False if it was pulled now."""
        installed = self.list_models()
        if self._matches(installed, model):
            return True
        logger.info("ollama: pulling embedding model %s (one-time download)", model)
        self.pull(model)
        return False

    def pull(self, model: str) -> None:
        try:
            with self._session.post(
                f"{self._base}/api/pull",
                json={"name": model, "stream": True},
                timeout=(self._timeout, None),  # read timeout None: pull streams long
                stream=True,
            ) as response:
                response.raise_for_status()
                last_status = ""
                for line in response.iter_lines():
                    if not line:
                        continue
                    event = json.loads(line)
                    if event.get("error"):
                        raise OllamaError(f"ollama pull failed: {event['error']}")
                    status = event.get("status") or ""
                    if status and status != last_status:
                        logger.info("ollama: %s", status)
                        last_status = status
        except requests.RequestException as exc:
            raise OllamaError(f"ollama pull request failed: {exc}") from exc
