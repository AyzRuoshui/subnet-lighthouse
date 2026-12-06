# Pitch — Subnet Lighthouse

**Track 2 · Developer Tools & Infrastructure · 2026 Bittensor Global Hackathon**

## One sentence

Every Bittensor subnet now publishes HTTP services on chain; Subnet Lighthouse
is the first tool that verifies those services actually work — before validators
and paying users find out the hard way.

## The problem

The 11.x SDK turned Bittensor into an on-chain service marketplace. A miner
publishes a URL, a document, one or more OpenAPI specs, a `btauth/1` signature
scheme and a Gamma payment endpoint. Validators and users are expected to call
those operations directly.

There is no verification layer between "published" and "working".

A scan of all 23 services on Finney (block 9,663,961, 2026-12-06) with this
tool found:

- **6 of 23 services cannot be used as published** (grade F);
- 5 documents are rejected by the official SDK itself;
- 2 services advertise operations as `open` that answer `401`;
- 4 services have no operation a client can call without guessing arguments;
- mean score 72/100; 1,801 operations audited.

Today the failure is discovered by a validator whose weights silently drop, or
by a paying customer whose integration breaks. Neither has a dashboard.

## The product

```bash
subnet-lighthouse scan --network finney
```

One command produces a self-contained report, a JSON snapshot, a diff against
the previous run, and a CI exit code.

- **Discover** — the same on-chain service set a validator sees.
- **Audit** — 16 checks: publisher matches hotkey, HTTPS specs, parseable
  OpenAPI, Gamma payment, auth consistency, documentation.
- **Probe** — real latency and availability, using only unsigned GET operations
  that declare no inputs. No keys, no money, no mutations.
- **Score** — 40 conformance / 10 DX / 30 availability / 20 latency, with caps
  that prevent "looks good on paper" from earning an A.
- **Diff & gate** — regressions are visible; CI fails before a broken service
  ships.

## Why now

The service model is new in SDK 11.x. The ecosystem's existing tooling —
SubnetScope, SubnetPulse, subnet-doctor, TaoLens, Yuma Replay, TensorSim — is
excellent at **chain state**: emissions, weights, consensus, incentive design.
None of them calls the service a miner actually sells. Lighthouse is the missing
other half, and it is complementary: a subnet health monitor tells you your
weights are stale; Lighthouse tells you your customers are getting 404s.

## Who pays

| Customer | Pain | Willingness to pay |
| --- | --- | --- |
| Subnet owners | Their subnet's services are the product; a dead endpoint kills trust and emissions | High — hosted status page + SLA report per subnet |
| Miners | One bad deploy silently zeroes their emission | Medium — preflight check, alerting |
| Validators | They waste stake calling dead services | Medium — API/feed |
| Accelerators / incubators | Due diligence on portfolio subnets | High — portfolio reports |
| DApps built on subnets | Dependency reliability | Medium — API |

## Business model

Open-source core (MIT) for adoption, paid hosted layer for operations:

1. **Hosted monitoring** — $49–199/month per subnet: scheduled scans, history,
   status page, Slack/webhook alerts, multi-region probes.
2. **CI** — free for open-source subnet repos, paid seats for private ones.
3. **SLA reports** — quarterly reliability reports for subnet owners,
   accelerators and listing sites.
4. **Support** — integration help for teams shipping on the service model.

The open-source CLI is the distribution channel; the hosted status page is the
product. This is the standard developer-tool motion (Sentry, Grafana, Vercel),
applied to a market that has no equivalent yet.

## Go-to-market

- **Week 1–4:** publish the "Bittensor Service Health Index" — an automated,
  reproducible weekly scan of every published service. Public, shareable, and
  immediately useful to subnet owners. Each report names the exact broken check,
  so it starts conversations rather than fights.
- **Week 4–8:** ship a GitHub Action and a preflight command; get it into subnet
  templates and launch checklists (Bitstarter, accelerators, HackQuest).
- **Week 8–12:** hosted status pages for the top 20 subnets by service count;
  convert the owners who appear in the index.
- **Partnerships:** TAO.app and listing sites need reliability data; validators
  need a "don't call dead services" feed; incubators need due diligence.

## Traction

- Working tool, 36 tests, deterministic mock fleet, CI, HTML/JSON/Markdown/JUnit.
- Live scan of all 23 Finney services and the single testnet service.
- Findings cross-checked against the official SDK: the five documents the SDK
  rejects are exactly the five Lighthouse flags as critical, plus one service
  that contradicts its own `open` declaration.
- Two real false-positive classes found and fixed during calibration (spec
  merging, path-level servers) — the tool agrees with `Service.call` on Chutes,
  Lium and blockmachine.

## Roadmap

- **v0.2:** scheduled scans, history, Prometheus, alerts, multi-region.
- **v0.3:** signed-operation verification with a disposable test hotkey,
  response-schema validation.
- **v0.4:** per-subnet status pages, policy files, badges.
- **Later:** the public reliability index for the Bittensor service economy.

## Why this team

Solo builder, full-stack engineer, shipped monitoring and CI tooling. Built the
entire submission during the hackathon: protocol research, SDK cross-validation,
implementation, tests, live calibration and the report you are reading.

## Ask

$1,500 first prize is nice. The more valuable ask is distribution: an
introduction to subnet owners and the teams maintaining subnet templates, so
"does your service pass Lighthouse?" becomes part of shipping a subnet.
