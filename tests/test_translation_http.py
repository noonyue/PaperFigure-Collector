"""Actual HTTP wire test on loopback, without an external/commercial model."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import json
from translation_providers import CompatibleAPIProvider
from translation_engine import TranslationEngine


def test_loopback_compatible_api_wire():
    events = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            events.append((self.path, json.loads(raw)))
            body = json.dumps(
                {"choices": [{"message": {"content": "神经元恢复。"}}]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        provider = CompatibleAPIProvider(
            base_url=f"http://127.0.0.1:{server.server_port}/v1",
            model="test-wire-model",
            model_version="fixture-1",
        )
        result = TranslationEngine(provider).translate("Neurons recover.")
        assert (
            result.zh_text == "神经元恢复。"
            and result.zh_status == "machine_translated"
        )
        assert events[0][0] == "/v1/chat/completions"
        assert events[0][1]["messages"][1]["content"] == "Neurons recover."
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_network_provider_circuit_prevents_repeat_timeouts():
    class Broken:
        identity = "network-test:1"
        method = "test"
        networked = True
        calls = 0

        def translate(self, *args, **kw):
            self.calls += 1
            raise ConnectionError("unavailable")

    provider = Broken()
    engine = TranslationEngine(provider)
    for index in range(8):
        result = engine.translate("Neurons recover. " + str(index))
        assert result.zh_status == "pending"
    assert provider.calls == 3 and "translation_service_circuit_open" in result.issues
