"""The health endpoint backs the compose healthcheck: it must answer."""

import json
import threading
import urllib.request

from knowledge_base_sync.health import HealthServer, StatusTracker


def test_status_tracker_update_and_snapshot():
    status = StatusTracker(agent_version="1.2.3")
    status.update(status="up_to_date", applied_version="v1")
    snap = status.snapshot()
    assert snap["status"] == "up_to_date"
    assert snap["applied_version"] == "v1"
    assert snap["agent_version"] == "1.2.3"


def test_status_tracker_concurrent_updates():
    status = StatusTracker()
    threads = [threading.Thread(target=status.update, kwargs={"last_error": str(i)}) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert status.snapshot()["last_error"] is not None


def test_healthz_serves_json():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    status = StatusTracker(agent_version="1.2.3")
    server = HealthServer(status, port)
    server.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as resp:
            assert resp.status == 200
            assert json.load(resp)["agent_version"] == "1.2.3"
    finally:
        server.stop()
