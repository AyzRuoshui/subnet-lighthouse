# Subnet Lighthouse

**The missing reliability layer for Bittensor's on-chain service economy.**

Bittensor subnets no longer ship a bare Axon port: a miner publishes an HTTPS
**service** on chain, with a JSON document, one or more OpenAPI specs, a
`btauth/1` signing scheme and a Gamma payment endpoint. Validators and users are
supposed to call those operations directly.

Nothing checks that any of it actually works.

Subnet Lighthouse does. It discovers every service published on a subnet,
validates the document against the rules the official client enforces, calls the
operations that can be called safely (unsigned GET, no inputs, no side effects),
scores each service, and gates a pull request when the published contract breaks.

[Live report](https://ayzruoshui.github.io/subnet-lighthouse/demo/finney-2026-12-06.html) · [Demo video, 87 s](https://ayzruoshui.github.io/subnet-lighthouse/demo/demo.mp4) · [Repository](https://github.com/AyzRuoshui/subnet-lighthouse)

```bash
pip install subnet-lighthouse[chain]
subnet-lighthouse scan --network finney
```

![Subnet Lighthouse report](docs/demo/report-screenshot.png)

## Why this exists

A scan of **all 23 services published on Finney at block 9,663,961
(2026-12-06)** found:

| Finding | Count |
| --- | ---: |
| Services published | 23 |
| Documents the official SDK itself rejects | 5 |
| Services that cannot be used as published (grade F) | 6 |
| Declared-open operations that answer `401` | 2 services |
| Services with no safely callable operation | 4 |
| Mean score | 72 / 100 |

The official `bittensor.services.discover()` already marks five documents as
unusable — a non-JSON body, a missing Gamma signature, an empty `publishers`
list. Nobody notices because the failure only surfaces when a validator calls
the service. On testnet the single published service is broken too.

The existing Bittensor tooling ecosystem is excellent at reading **chain state**:
weights, emissions, Yuma consensus, metagraph health. Lighthouse looks at the
other half — the HTTP surface where the commodity is actually delivered. It is
complementary to a subnet health monitor, not a replacement.

## What it does

1. **Discover** — reads `SubtensorModule.Services` through the official SDK
   (`bittensor.services.discover`), or a registry file for CI/local fleets.
2. **Audit** — 16 checks over the document and its specs: publisher matches the
   on-chain hotkey, every spec is HTTPS, parses, exposes operations, declares
   `btauth/1`, publishes a balance URL, documents itself.
3. **Probe** — measures real latency and availability with requests that can
   never cost money or change state: unsigned, GET/HEAD only, and only
   operations that declare **no parameters and no body**. Optional inputs are
   skipped too — calling `balance` without `?hotkey=` and reporting the resulting
   `422` as an outage is how monitors lie.
4. **Score** — conformance 40, developer experience 10, availability 30,
   latency 20; transparent, recomputable from the JSON snapshot.
5. **Diff** — compares two snapshots by `(netuid, hotkey)` and reports new,
   vanished, degraded and improved services, plus latency regressions.
6. **Gate** — exits non-zero on policy breaches, emits JUnit XML and Prometheus-
   friendly JSON for CI.

## Install

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[chain,dev]"     # chain extra = official bittensor SDK
```

Python 3.10+. The core has four dependencies (`httpx`, `typer`, `rich`,
`PyYAML`); the SDK is optional.

## Quickstart

Scan every service on mainnet:

```bash
subnet-lighthouse scan --network finney --samples 2 --out report/
```

Limit to subnets, or one service:

```bash
subnet-lighthouse scan --network finney --netuid 64 --netuid 51
subnet-lighthouse scan --url https://api.chutes.ai/gamma/services.json
```

Run the deterministic mock fleet — eight services, each with a different failure
mode — with no network and no chain:

```bash
python examples/mock_fleet.py &          # writes examples/mock-registry.json
subnet-lighthouse scan --registry examples/mock-registry.json --allow-local
```

The command writes `lighthouse-<timestamp>.html`, `.json` and `.md`. Open the
HTML file; it has no external assets.

Re-render or diff without touching the network:

```bash
subnet-lighthouse report report/lighthouse-20261206T154302.json
subnet-lighthouse diff old.json new.json
```

## Scoring

| Component | Points | What earns them |
| --- | ---: | --- |
| Conformance | 40 | 12 document checks (publisher, specs, Gamma payment, auth, operations) |
| Developer experience | 10 | description, docs link, operation summaries, breadth |
| Availability | 30 | piecewise curve over the success rate of safe probes |
| Latency | 20 | p95: 20 points ≤100 ms, 10 at 1 s, 0 at 10 s |

Rules that prevent flattering scores:

- A failed **critical** check (unusable document, publisher mismatch, broken
  spec, missing Gamma payment) caps the service at 55 — an F, because a client
  following the document cannot use it.
- A service with operations but **no safe probe** is capped at 85 — a B, never
  an A. "Looks fine on paper" is not evidence.
- A p95 above 5 s caps at C; above 8 s caps at D.
- Half of the calls failing scores 4/30 on availability, not 15/30.
- Operation merging mirrors the official client: later specs override earlier
  operations with the same id, and path-level `servers` override the root
  (Chutes publishes exactly this shape; getting it wrong produced a false 404
  during development).

## Safety guarantees

Lighthouse is designed to be safe to point at someone else's production service:

- **No signing.** No request carries `X-Bittensor-Signature`; no hotkey is ever
  loaded. Gamma credits cannot move.
- **No mutation.** POST/PUT/PATCH/DELETE are never called. Only GET/HEAD.
- **No guessing.** Operations with any declared parameter or body are skipped,
  even optional ones.
- **No wallet, no TAO.** Reading the chain is public RPC; probing is plain HTTPS.
- **Bounded.** Per-request timeout, per-service operation cap, global
  concurrency cap, response-size cap.
- **Redirects are not followed for probes** (only for unsigned document reads),
  so a signed request could never be replayed to another host.

## CLI

```
subnet-lighthouse scan     discover + audit + probe + report (+ optional gate)
subnet-lighthouse report   re-render a saved JSON snapshot
subnet-lighthouse diff     compare two snapshots (exit 1 on regressions)
subnet-lighthouse gate     enforce policy on a snapshot (exit 1 on breach)
subnet-lighthouse badge    write an SVG score badge
```

`scan` options worth knowing:

| Option | Meaning |
| --- | --- |
| `--network finney\|test\|local\|ws://…` | chain to read |
| `--netuid N` (repeatable) | limit to subnets |
| `--registry FILE` | offline/CI mode |
| `--allow-local` | permit `http://` and private hosts (mock fleet, localnet) |
| `--samples N` | samples per operation (default 2) |
| `--max-operations N` | safe operations probed per service (default 3) |
| `--timeout S` | per-request timeout (default 10) |
| `--no-probe` | document audit only |
| `--diff-against OLD.json` | annotate the report with changes |
| `--min-score`, `--fail-on`, `--max-p95`, `--require-probe` | CI gate |

`--fail-on` accepts `never|minor|major|critical`.

## CI

```yaml
- name: Subnet Lighthouse
  run: |
    pip install subnet-lighthouse[chain]
    subnet-lighthouse scan --network test --netuid 482 \
      --samples 2 --out lighthouse --formats html,json,junit \
      --min-score 80 --fail-on major
- uses: actions/upload-artifact@v4
  if: always()
  with:
    name: lighthouse-report
    path: lighthouse/
```

`gate` also works on a snapshot produced elsewhere:

```bash
subnet-lighthouse gate lighthouse.json --min-score 80 --max-p95 1500 --require-probe
```

## What the report contains

- Network-wide KPIs and a per-subnet table (services, A/B, C/D, F, median,
  worst offenders).
- One card per service: grade, all four subscores, operations, success rate,
  p95, every check with its evidence, every probe with status and latency,
  signed operations challenged without credentials.
- A change section when `--diff-against` is used.
- A self-contained HTML file, plus JSON (the source of truth) and Markdown.

## Architecture

```
discovery.py   chain (bittensor.services.discover) | registry | single URL
document.py    fetch + parse the service document and OpenAPI 3 / Swagger 2
audit.py       16 checks, weighted, each with human-readable evidence
probe.py       bounded async GET/HEAD probes, credential-free
scoring.py     transparent 40/10/30/20 model with anti-flattery caps
diff.py        snapshot comparison keyed by (netuid, hotkey)
gate.py        policy evaluation + JUnit XML
report.py      self-contained HTML / Markdown
badge.py       SVG badge
cli.py         typer entry points
```

The JSON snapshot is the contract: every report, gate and diff reads only that
file, so a scan can run in one job and be judged in another.

## Tests

```bash
python -m pytest -q      # 36 tests
```

The suite runs a real eight-service HTTP fleet in-process (healthy, slow, flaky,
broken document, missing payment, auth-only, missing publisher, broken spec) and
asserts on audits, probes, scoring, diffs, reports, CLI exit codes and JUnit
output. No network access is required.

## Compatibility

- Bittensor SDK **11.x** service model (`SubtensorModule.Services`,
  `bittensor.services.discover`, `btauth/1`).
- OpenAPI 3.x and Swagger 2.0, JSON or YAML specs.
- Works with `localnet` through `--allow-local`; honours path-level `servers`.
- Python 3.10–3.13.

## Limitations

- Lighthouse measures from **one vantage point**. A service that is slow only
  from this region will look slow; the latency score is a signal, not a verdict.
- Availability is sampled, not continuous. Use `--samples` and run it on a
  schedule for a real SLA picture.
- Operations that require inputs are audited but not called. That is deliberate.
- The operation count is what the **published spec** declares. The SDK may skip
  a subset it cannot express (cookies, multipart encodings); the report counts
  what a reader of the document would see.
- Signed operations are only checked for rejecting unsigned callers; Lighthouse
  never verifies a valid signature path because that would require a key.

## Hackathon disclosure

Built for the **2026 Bittensor Global Hackathon** (HackQuest), Track 2 —
Developer Tools & Infrastructure. All code in this repository was written during
the hackathon window (first commit 2026-12-06). No pre-existing project is
reused. The live Finney scan in `docs/demo/` was produced by this code on
2026-12-06.

## License

MIT — see [LICENSE](LICENSE).
