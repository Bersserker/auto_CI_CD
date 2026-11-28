"""Exercise demo traffic against HTTP, including controlled and unexpected errors."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from types import SimpleNamespace

import pytest

from scripts import monitoring_traffic as traffic
from src.api.models import CreditRequest


@pytest.mark.parametrize("unexpected", [False, True])
def test_traffic_count_incident_and_cleanup(tmp_path, monkeypatch, unexpected):
    marker = tmp_path / "fail"
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            CreditRequest(**body)
            received.append(marker.exists())
            self.send_response(500 if unexpected else 503 if marker.exists() else 200)
            self.end_headers()
            self.wfile.write(b'{"prediction": 0}')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    times = iter([0, 0, 16, 31])
    monkeypatch.setattr(
        traffic,
        "time",
        SimpleNamespace(monotonic=lambda: next(times), sleep=lambda _: None),
    )
    try:
        counts = traffic.generate(
            f"http://127.0.0.1:{server.server_port}", 5, 3, marker
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert received == [False, True, False]
    assert counts == (
        {"success": 0, "expected_503": 0, "unexpected": 3}
        if unexpected
        else {"success": 2, "expected_503": 1, "unexpected": 0}
    )
    assert not marker.exists()
