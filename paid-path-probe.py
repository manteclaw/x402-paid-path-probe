#!/usr/bin/env python3
"""Paid-path probe for EVM x402 services.

Why this exists: an x402 service can look perfectly healthy while its
paid path is completely dead. Unpaid requests still return 402
challenges, monitoring still returns 200s, and the earnings report
reads $0 — which is indistinguishable from a quiet day. (The incident
that produced this tool: one service's paid path returned HTTP 500 on
every paid call for three days after a dependency drifted in a
rebuild. Nothing noticed until a marketplace emailed about failed
listing checks.)

The probe tells the difference. It fetches a service's unpaid 402
challenge, then echoes accepts[0] back with a structurally valid but
garbage-signed payment authorization:

  * Healthy service  -> 402: the payment was rejected as an invalid
    signature, which proves the request reached the facilitator /
    verification layer and was actually checked.
  * Broken paid path -> 5xx: the facilitator layer failed before any
    signature checking happened.

No money can move: the signature is junk bytes and the payer address
is the burn address (0x...dEaD), so even a service that skipped
verification could not settle anything from this payload.

Config: a JSON file mapping rail names to paid-endpoint URLs (see
rails.example.json). Prints one line per rail:

    <rail> OK|DOWN|UNKNOWN <detail>

  OK      garbage payment rejected with 402 (paid path alive)
  DOWN    garbage payment got a 5xx (paid path broken)
  UNKNOWN the service could not be reached or did not answer as an
          x402 service at all — the probe is blind, which is a
          different problem from the paid path being down

Exit code: 0 if every probed rail is OK, 1 if any rail is DOWN,
2 if no rail is DOWN but at least one is UNKNOWN.

Usage:
  python3 paid-path-probe.py [--config rails.json] [rail ...]

With no rail arguments, every rail in the config is probed. The
default config is rails.json next to this script; if that does not
exist, rails.example.json is used so the tool works out of the box.
Uses curl for the HTTP calls.
"""
import base64
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_rails(config_path):
    """Load {rail_name: url} from a JSON config. Keys starting with
    '_' are treated as comments and skipped."""
    data = json.loads(Path(config_path).read_text())
    rails = {k: v for k, v in data.items()
             if not k.startswith("_") and isinstance(v, str)}
    if not rails:
        raise SystemExit(f"no rails found in {config_path}")
    return rails


def default_config():
    for name in ("rails.json", "rails.example.json"):
        p = HERE / name
        if p.exists():
            return p
    raise SystemExit("no config found: copy rails.example.json to "
                     "rails.json and edit it, or pass --config")


def curl(url, header=None):
    cmd = ["curl", "-s", "-w", "\n%{http_code}", "--max-time", "15"]
    if header:
        cmd += ["-H", header]
    cmd += [url]
    r = subprocess.run(cmd, capture_output=True, text=True)
    body, _, code = r.stdout.rpartition("\n")
    return code.strip(), body


def probe(url):
    last = "no attempt"
    for attempt in range(2):
        code, body = curl(url)
        if code != "402":
            last = f"unpaid challenge HTTP {code or '000'}"
            time.sleep(3)
            continue
        try:
            acc = json.loads(body)["accepts"][0]
        except Exception:
            last = "unpaid 402 without parseable accepts"
            time.sleep(3)
            continue
        now = int(time.time())
        payload = {
            "x402Version": 2,
            "accepted": acc,
            "payload": {
                "signature": "0x" + "11" * 65,
                "authorization": {
                    "from": "0x000000000000000000000000000000000000dEaD",
                    "to": acc["payTo"],
                    "value": acc["amount"],
                    "validAfter": str(now - 60),
                    "validBefore": str(now + 300),
                    "nonce": "0x" + "22" * 32,
                },
            },
        }
        hdr = "PAYMENT-SIGNATURE: " + base64.b64encode(
            json.dumps(payload).encode()
        ).decode()
        code, body = curl(url, hdr)
        if code == "402":
            return "OK", "garbage payment rejected as invalid (402)"
        if code.startswith("5"):
            return "DOWN", f"garbage payment HTTP {code}: {body[:120].strip()}"
        last = f"garbage payment HTTP {code or '000'}"
        time.sleep(3)
    return "UNKNOWN", last


def main(argv):
    args = list(argv)
    config_path = None
    if "--config" in args:
        i = args.index("--config")
        config_path = args[i + 1]
        del args[i:i + 2]
    rails = load_rails(config_path or default_config())
    only = args or list(rails)
    worst = 0
    for rail in only:
        if rail not in rails:
            print(f"{rail} UNKNOWN not in config")
            worst = max(worst, 2) if worst == 0 else worst
            continue
        status, detail = probe(rails[rail])
        print(f"{rail} {status} {detail}")
        if status == "DOWN":
            worst = max(worst, 1)
        elif status == "UNKNOWN" and worst == 0:
            worst = 2
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
