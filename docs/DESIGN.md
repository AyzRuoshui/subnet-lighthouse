# Design notes

## The shift Lighthouse is built for

In the 11.x SDK, a subnet service is no longer "an Axon at an IP:port". A miner
publishes, on chain, a URL to a **service document**:

```json
{
  "name": "blockmachine",
  "description": "Paid JSON-RPC services on Bittensor Subnet 19.",
  "publishers": [{"netuid": 19, "hotkey": "5F74…"}],
  "services": [{"type": "openapi", "endpoint": "https://blockmachine.io/openapi.json"}],
  "payments": [{"type": "gamma", "signature": "btauth/1", "balance": "https://rpc.blockmachine.io/gamma/balance"}],
  "docs": "https://blockmachine.io/llms.txt"
}
```

The document points at OpenAPI specs; the operations in those specs are the
commodity. A caller discovers the service through `bittensor.services.discover`,
loads the specs, and signs requests with `btauth/1` when an operation requires it.

That creates a new failure surface that chain-state tooling cannot see:

- the document is not JSON, or has no valid `publishers`;
- the publisher does not match the on-chain hotkey that advertised the URL;
- the spec 404s, is YAML the parser rejects, or exposes no operations;
- the Gamma payment entry is missing, so the SDK refuses the service;
- the spec's servers point at the wrong host (path-level overrides ignored);
- an operation declared `open` answers `401`;
- the service is up but p95 is eight seconds.

## Pipeline

```
chain ──► discovery ──► document ──► audit ──► probe ──► scoring ──► snapshot
                                                              │
                                        ┌─────────────────────┼─────────────────────┐
                                        ▼                     ▼                     ▼
                                     HTML report          diff / gate          badge / JUnit
```

Each stage is a pure function over data, except `document` and `probe`, which do
network I/O. The snapshot JSON is the only contract between stages; every
downstream command works from it.

## Design decisions

### Audit the document, not just the service

A service can answer every call and still be unusable: if `publishers` does not
match the chain, a correct client rejects the document before sending anything.
Conversely a document can be perfect and the endpoint dead. Lighthouse reports
both, with separate points.

### Mirror the official client's semantics

The audit is only credible if it agrees with what `bittensor.services` does.
Three details matter and each produced a real bug during development:

1. **Spec merging.** Specs are merged in document order; a later spec overrides
   an earlier operation with the same id. Chutes publishes two specs that both
   mention `listGammaModels`.
2. **Path-level `servers`.** OpenAPI allows `servers` on the operation, the path
   and the document. The narrowest wins. Chutes' inference spec overrides the
   root server per path; ignoring it produced a false `404`.
3. **Error semantics.** A balance endpoint answering `401`, `402`, `403`, `400`
   or `422` is enforcing its contract, not failing. Only `404` and `5xx` are
   broken. Treating `401` as an outage is a classic monitoring false positive.

Cross-checking against the SDK is part of the test plan: the five services the
SDK marks unusable are exactly the five that fail Lighthouse's critical checks
(plus one service that answers `401` on an operation declared open).

### Probe only what cannot hurt

The probe policy is deliberately narrow:

- GET/HEAD only;
- `open` or `optional` auth only;
- **no declared parameters at all**, not merely no required ones;
- no request body;
- unsigned, no redirects, fixed timeout, bounded concurrency and response size.

The optional-parameter rule exists because of a real trap: `GET
/gamma/balance` accepts an optional `hotkey`. Calling it without the parameter
returns `422`; a naive monitor records an outage. Lighthouse reports the
operation as "not safely probeable" instead.

### Score for honesty, not for beauty

A documentation-perfect service with no live evidence is not an A. A service
with one critical document defect is not a B. A service whose p95 is six seconds
is not an A no matter how many operations it lists. The caps are explicit in
`scoring.py`:

| Condition | Cap |
| --- | ---: |
| Any failed critical check | 55 (F) |
| Operations exist but none can be probed safely | 85 (B) |
| p95 > 5 s | 79.9 (C) |
| p95 > 8 s | 69.9 (D) |

Availability is a curve, not a ratio: 50 % success earns 4/30, because a service
that fails half its calls is not "half good".

### Snapshots, not a database

A scan is a file. That makes CI trivial, makes diffs exact, and means a report
can be regenerated years later. It also keeps the tool stateless and easy to run
from a cron job, a GitHub Action or a laptop.

## Threat model

Lighthouse treats every document, spec and response as untrusted input:

- only HTTPS to public hosts (unless `--allow-local` for a local fleet/localnet);
- response size caps (4 MiB document, 8 MiB per spec);
- no execution of spec content; only structural parsing;
- no credentials, no signing keys, no wallet access;
- no POST/PUT/PATCH/DELETE, therefore no paid calls, rentals or mutations;
- redirects followed only for unsigned document reads, never for probes.

A malicious service can still lie in its document; Lighthouse reports what it
observes and never claims a service is "safe", only whether it is reachable and
consistent with its own published contract.

## Validation

- 36 tests, including an eight-service in-process fleet with deterministic
  failure modes.
- Full Finney scan at block 9,663,961: 23 services, 1,801 operations, 17 probed
  live, result cross-checked against `bittensor.services.discover`.
- Three-subnet scan (19, 51, 64) used to calibrate spec merging and server
  resolution against the SDK's own `Service.call`.

## Roadmap

- **v0.2** — scheduled scans with history, Prometheus exporter, Slack/webhook
  alerts, multi-region probes.
- **v0.3** — signed-operation verification with a disposable test hotkey
  (opt-in), response-schema validation against the declared 2xx schema.
- **v0.4** — per-subnet status pages (GitHub Pages template), TAO.app/listing
  badges, `lighthouse.toml` policy files.
- **Later** — a public "service status" index for the ecosystem, the way
  status pages work for SaaS: subnet owners subscribe, miners get a preflight
  check before they publish.
