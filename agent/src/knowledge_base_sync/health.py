"""Lightweight health endpoint for the compose healthcheck and monitoring."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

logger = logging.getLogger(__name__)


class StatusTracker:
    """Thread-safe status snapshot shared between the sync loop and the health server."""

    def __init__(self, agent_version: str | None = None):
        self._lock = threading.Lock()
        self._status: dict = {
            "status": "starting",
            "agent_version": agent_version,
            "applied_version": None,
            "stack_update": None,
            "last_error": None,
        }

    def update(self, **fields) -> None:
        with self._lock:
            self._status.update(fields)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._status)


def make_handler(status: StatusTracker):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/healthz", "/health"):
                self.send_response(404)
                self.end_headers()
                return
            body = json.dumps(status.snapshot()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            logger.debug("health: " + fmt, *args)

    return Handler


class HealthServer:
    def __init__(self, status: StatusTracker, port: int):
        self._status = status
        self._port = port
        self._server: ThreadingHTTPServer | None = None

    def start(self) -> None:
        if self._port <= 0:
            return
        try:
            self._server = ThreadingHTTPServer(("0.0.0.0", self._port), make_handler(self._status))
        except OSError as exc:
            logger.error("health: could not bind port %s (%s) — continuing without it", self._port, exc)
            return
        import threading

        thread = threading.Thread(target=self._server.serve_forever, name="health", daemon=True)
        thread.start()
        logger.info("health: serving /healthz on :%s", self._port)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server = None
