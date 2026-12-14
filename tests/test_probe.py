"""Tests for paid-path-probe.py against a local stub x402 server.

Three stub modes pin the three states:
  healthy -> 402 challenge, then 402 on the garbage payment  => OK
  broken  -> 402 challenge, then 500 on the garbage payment  => DOWN
  plain   -> 200 for everything (not an x402 service)        => UNKNOWN
No external network is used; the stub listens on 127.0.0.1.
"""
import importlib.util
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "probe", ROOT / "paid-path-probe.py")
probe_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe_mod)

CHALLENGE = json.dumps({
    "x402Version": 2,
    "accepts": [{
        "scheme": "exact",
        "network": "eip155:8453",
        "amount": "10000",
        "payTo": "0x0000000000000000000000000000000000000001",
        "asset": "0x0000000000000000000000000000000000000002",
    }],
}).encode()


def make_handler(mode):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paid = "PAYMENT-SIGNATURE" in (self.headers.get("Payment-Signature")
                                           or "") or \
                   any(k.lower() == "payment-signature" for k in self.headers)
            if mode == "plain":
                code, body = 200, b"hello"
            elif not paid:
                code, body = 402, CHALLENGE
            elif mode == "healthy":
                code, body = 402, b'{"error":"invalid signature"}'
            else:  # broken
                code, body = 500, b"facilitator exploded"
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    return Handler


class TestProbeStates(unittest.TestCase):
    def run_probe(self, mode):
        server = HTTPServer(("127.0.0.1", 0), make_handler(mode))
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/paid"
            return probe_mod.probe(url)
        finally:
            server.shutdown()

    def test_healthy_rail_is_ok(self):
        status, _ = self.run_probe("healthy")
        self.assertEqual(status, "OK")

    def test_broken_facilitator_is_down(self):
        status, detail = self.run_probe("broken")
        self.assertEqual(status, "DOWN")
        self.assertIn("500", detail)

    def test_non_x402_service_is_unknown(self):
        status, _ = self.run_probe("plain")
        self.assertEqual(status, "UNKNOWN")


class TestConfig(unittest.TestCase):
    def test_example_config_loads_and_skips_comments(self):
        rails = probe_mod.load_rails(ROOT / "rails.example.json")
        self.assertIn("base", rails)
        self.assertIn("polygon", rails)
        self.assertFalse(any(k.startswith("_") for k in rails))


if __name__ == "__main__":
    unittest.main()
