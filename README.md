# x402 Paid-Path Probe

A health check that can tell the difference between *"nobody bought
anything today"* and *"nobody **can** buy anything today."*

## The failure mode

An x402 service whose paid path is broken looks healthy from every
normal angle:

- Unpaid requests still return proper **402** challenges.
- The site, the catalog, and the health endpoint still return **200**.
- The earnings report reads **$0** — identical to a quiet day.

The breakage only shows when a real payment arrives and the
facilitator / verification layer fails before checking it. This probe
was written after exactly that incident: a production service's paid
path returned HTTP 500 on every paid call for **three days** following
a dependency drift in a rebuild, and the first signal was a
marketplace emailing about failed listing checks — not any monitor.

## How it works

For each configured service, the probe:

1. Fetches the unpaid **402 challenge**.
2. Echoes `accepts[0]` back with a structurally valid but
   **garbage-signed** payment authorization (junk signature bytes,
   payer = the burn address `0x000000000000000000000000000000000000dEaD`).
3. Reads the verdict from the response:

| Result | Meaning |
|--------|---------|
| **402** | The payment was rejected as an invalid signature — it *reached* the verification layer and was checked. Paid path is alive. |
| **5xx** | The facilitator layer failed before signature checking. Paid path is **down**, however healthy everything else looks. |
| anything else / unreachable | The probe couldn't get a readable answer — see UNKNOWN below. |

**No money can move.** The signature is junk and the payer is the
burn address, so there is nothing valid to settle even against a
service that somehow skipped verification.

## States

```
<rail> OK|DOWN|UNKNOWN <detail>
```

- `OK` — garbage payment rejected with 402. Paid path alive.
- `DOWN` — garbage payment got a 5xx. Paid path broken; act on this.
- `UNKNOWN` — the service didn't answer as an x402 service at all
  (unreachable, no parseable challenge, unexpected status). The probe
  is blind, which is a *different* problem from DOWN and shouldn't page
  the same way.

Exit code: `0` all OK · `1` any DOWN · `2` no DOWN but at least one
UNKNOWN — so cron and CI can alert on `1`, ticket on `2`, and ignore
`0`.

## Install

Python 3.10+, standard library only, plus `curl` on PATH (used for the
HTTP calls). No API keys, no accounts, nothing to sign up for.

## Usage

```bash
cp rails.example.json rails.json   # then edit in your own services
python3 paid-path-probe.py             # probe every rail in the config
python3 paid-path-probe.py base        # probe just one
python3 paid-path-probe.py --config other.json
```

Config format — a JSON object mapping rail names to paid-endpoint
URLs. Keys starting with `_` are treated as comments:

```json
{
  "_comment": "my services",
  "base":    "https://example.com/premium/some-endpoint",
  "polygon": "https://example.com/gas/tracker"
}
```

`rails.example.json` ships with two real public services (the author's
own production x402 rails) as working examples, so the probe runs out
of the box. With no `--config`, the probe uses `rails.json` next to
the script if present, else the example file.

Run it on a schedule (every few hours is plenty) and alert on exit
code 1:

```cron
21 */6 * * *  cd /path/to/x402-paid-path-probe && python3 paid-path-probe.py || echo "paid path alert: $?"
```

## Limits

- EVM `exact`-scheme services: the probe builds an EIP-3009-style
  authorization from `accepts[0]`. Non-EVM rails need a different
  payload shape and are out of scope.
- It proves the verification layer *answers correctly for an invalid
  payment*. It does not prove a real payment settles end-to-end — run
  an occasional real paid call for that.
- A service that rate-limits or WAF-blocks the probe's two rapid
  requests can read as UNKNOWN; the detail line says what it saw.

## Tests

```bash
python3 -m unittest discover -s tests
```

The tests run the probe against a local stub server (no external
network) and pin all three states — healthy → OK, 500-on-payment →
DOWN, non-x402 → UNKNOWN.

## License

MIT — see `LICENSE`.
