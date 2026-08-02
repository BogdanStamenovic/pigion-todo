import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = (
    Path(__file__).parents[1] / "skills" / "manage-pigion-todos" / "scripts" / "pigion_request.py"
)
SPEC = importlib.util.spec_from_file_location("pigion_request", SCRIPT)
assert SPEC and SPEC.loader
pigion_request = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pigion_request)


def test_skill_sends_authenticated_natural_language_request():
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers["Content-Length"])
            received["path"] = self.path
            received["key"] = self.headers["X-Pigion-Key"]
            received["body"] = json.loads(self.rfile.read(length))
            encoded = json.dumps({"response": "Added task 1: Buy coffee."}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format, *args):  # noqa: A002
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        request = "Add buy coffee tomorrow morning as high priority"
        payload = pigion_request.make_payload(request, "codex-test")
        answer = pigion_request.send(
            f"http://127.0.0.1:{server.server_port}", "secret-test-key", payload, 2
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()

    assert answer == "Added task 1: Buy coffee."
    assert received == {
        "path": "/api/v1/voice",
        "key": "secret-test-key",
        "body": {
            "text": request,
            "session_id": "codex-test",
            "client": "codex-skill",
        },
    }
