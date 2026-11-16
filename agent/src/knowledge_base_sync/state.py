"""Persistent agent state (applied version, last check, last error)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class StateStore:
    FILENAME = "state.json"

    def __init__(self, directory: Path):
        self._path = Path(directory) / self.FILENAME
        self._data: dict = {}
        self._load()

    def _load(self) -> None:
        try:
            self._data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._data = {}
        except (OSError, ValueError) as exc:
            logger.warning("state: could not read %s (%s) — starting fresh", self._path, exc)
            self._data = {}

    @property
    def applied_version(self) -> str | None:
        return self._data.get("applied_version")

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def save(self, **updates) -> None:
        self._data.update(updates)
        self._data["updated_at"] = _now_iso()
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(self._data, indent=2, sort_keys=True), encoding="utf-8"
            )
        except OSError as exc:
            logger.error("state: could not write %s: %s", self._path, exc)
