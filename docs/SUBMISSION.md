# Submission — 2026 Bittensor Global Hackathon

**Track:** Developer Tools & Infrastructure ($3,000)
**Project:** Subnet Lighthouse
**Builder:** AyzRuoshui (solo)
**Built:** 2026-12-06, entirely during the hackathon window

## One-liner

Subnet Lighthouse discovers every service a Bittensor subnet publishes on chain,
audits the document and OpenAPI specs, probes the operations that can be called
safely, scores reliability and conformance, and fails CI when the published
contract breaks.

## Links

| Item | URL |
| --- | --- |
| GitHub repository | https://github.com/AyzRuoshui/subnet-lighthouse |
| Live HTML report (Finney, 23 services) | https://ayzruoshui.github.io/subnet-lighthouse/demo/finney-2026-12-06.html |
| Mock-fleet report (offline demo) | https://ayzruoshui.github.io/subnet-lighthouse/demo/mock-fleet.html |
| Demo video (87 s, 720p) | https://ayzruoshui.github.io/subnet-lighthouse/demo/demo.mp4 |
| Written pitch / GTM | [`docs/PITCH.md`](PITCH.md) |
| Design notes | [`docs/DESIGN.md`](DESIGN.md) |

## What was built

1. **Discovery** over the 11.x service registry (`SubtensorModule.Services`) via
   the official SDK, plus registry/URL modes for CI and localnet.
2. **A 16-check document audit** that mirrors the client's real acceptance rules:
   publisher/hotkey match, HTTPS specs, parseable OpenAPI, `btauth/1`, Gamma
   payment, auth consistency, documentation quality.
3. **A safe prober**: unsigned GET/HEAD only, no declared parameters, bounded
   concurrency, no redirects, response-size caps. It cannot spend Gamma or
   mutate a service.
4. **A transparent score** (40 conformance / 10 DX / 30 availability /
   20 latency) with caps: critical defect → F, no live evidence → B at best,
   p95 > 5 s → C at best.
5. **Snapshot diffing** by `(netuid, hotkey)`: new, vanished, improved,
   degraded, latency regressions.
6. **A CI gate**: `--min-score`, `--fail-on`, `--max-p95`, `--require-probe`,
   exit codes, JUnit XML, SVG badge.
7. **Self-contained HTML report** with per-service evidence, plus JSON and
   Markdown. No external assets.
8. **An eight-service mock fleet** with deterministic failure modes, used by the
   test suite and the offline demo.

## Evidence

Full Finney scan at block **9,663,961** (2026-12-06):

- 23 services, 1,801 operations, 17 probed live, mean score 72.
- 6 services cannot be used as published.
- The 5 documents rejected by `bittensor.services.discover()` are exactly the 5
  Lighthouse flags with critical findings.
- 2 services declare operations `open` that answer `401`.
- 4 services expose no operation callable without guessing arguments.

Cross-validation: `Service.call("listGammaModels")` on Chutes returns `200` from
`api.chutes.ai`; Lighthouse initially reported `404` because it missed
path-level `servers`, fixed before submission. This is documented in
`docs/DESIGN.md` as a calibration case.

## How to run

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[chain,dev]"
python -m pytest -q                     # 36 tests, no network
subnet-lighthouse scan --network finney --samples 2 --out report/
```

Offline:

```bash
python examples/mock_fleet.py &
subnet-lighthouse scan --registry examples/mock-registry.json --allow-local
```

## How this maps to the judging criteria

| Criterion | Weight | Evidence |
| --- | ---: | --- |
| Problem relevance & significance | 10% | 6/23 mainnet services unusable; the 11.x service model has no verification layer; findings match the SDK's own rejections |
| Practical utility & impact | 25% | One command replaces manual curl-and-pray; CI gate prevents broken publishes; diff catches regressions; usable by owners, miners and validators |
| Technical execution & reliability | 25% | 36 tests, deterministic mock fleet, live SDK cross-checks, bounded I/O, explicit false-positive fixes, JSON snapshot contract |
| Originality & differentiation | 10% | First tool aimed at the on-chain HTTP service surface; existing tools read chain state (weights/emissions/consensus) |
| Developer experience & adoption | 15% | `pip install`, one command, self-contained HTML, README, design notes, Makefile, GitHub Action, offline mode |
| Interoperability & extensibility | 15% | Official SDK `discover`, OpenAPI 3.x + Swagger 2.0, `btauth/1`, localnet, JUnit/JSON/Markdown, Python API |

## Demo script (≈4 minutes)

1. `subnet-lighthouse scan --network finney --samples 2` — show the table:
   23 services, 6 F, mean 72.
2. Open the HTML report — show a failing service (SN80), a gated service (SN19)
   and a healthy one (SN64).
3. `subnet-lighthouse scan --registry examples/mock-registry.json --allow-local`
   — deterministic fleet: healthy, slow, flaky, broken doc, no payment,
   auth-only, no publisher, bad spec.
4. `subnet-lighthouse gate ... --min-score 80 --fail-on critical` → exit 1.
5. `subnet-lighthouse diff old.json new.json` → regressions.
6. Point at `docs/DESIGN.md` for the SDK calibration story.

## Disclosure

No pre-existing project was used. Every line was written during the hackathon
(first commit 2026-12-06). The tool is read-only by design: no wallet, no
signing, no TAO, no Gamma spend. The live scan used public RPC.
