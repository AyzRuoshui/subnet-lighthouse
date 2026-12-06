"""Safe, credential-free probing of a published service.

Design rules, in order of importance:

1. **Never spend money.**  No request is signed, so no Gamma credits can move.
2. **Never mutate.**  Only GET/HEAD operations without required inputs are
   called.  A ``POST /rentals`` is exactly the kind of call a monitor must not
   make on somebody else's service.
3. **Never guess.**  A service whose operations all need inputs or signatures is
   reported as "not safely probeable", not probed with made-up arguments.
4. **Always measure the same way.**  Fixed user agent, timeout and sample count,
   so snapshots are comparable over time.
"""

from __future__ import annotations

import asyncio
import statistics
import time
from dataclasses import dataclass, field

import httpx

from .document import USER_AGENT, safe_probe_operations
from .models import ProbeSample, ProbeStats, ServiceRecord


@dataclass
class ProbeConfig:
    samples: int = 2
    concurrency: int = 8
    timeout: float = 10.0
    max_operations: int = 3
    max_gated_checks: int = 2
    allow_local: bool = False
    probe_balance: bool = True


@dataclass
class ProbeOutcome:
    samples: list[ProbeSample] = field(default_factory=list)
    gated: list[ProbeSample] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return round(ordered[index], 1)


def summarise(samples: list[ProbeSample]) -> ProbeStats:
    stats = ProbeStats(samples=len(samples))
    latencies = [s.latency_ms for s in samples if s.ok and s.latency_ms is not None]
    stats.ok = sum(1 for s in samples if s.ok)
    stats.failed = stats.samples - stats.ok
    for sample in samples:
        if sample.status is not None:
            stats.status_codes[str(sample.status)] = stats.status_codes.get(str(sample.status), 0) + 1
    if latencies:
        stats.p50_ms = round(statistics.median(latencies), 1)
        stats.p95_ms = _percentile(latencies, 0.95)
        stats.min_ms = round(min(latencies), 1)
        stats.max_ms = round(max(latencies), 1)
    return stats


async def _call(
    client: httpx.AsyncClient, url: str, method: str, timeout: float
) -> ProbeSample:
    started = time.perf_counter()
    try:
        response = await client.request(
            method,
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,
        )
        elapsed = (time.perf_counter() - started) * 1000
        content_type = response.headers.get("content-type", "")
        ok = 200 <= response.status_code < 300
        error = "" if ok else f"HTTP {response.status_code}"
        if ok and "json" in content_type:
            try:
                response.json()
            except ValueError:
                ok, error = False, "declared JSON but body does not parse"
        return ProbeSample(
            target="",
            url=url,
            ok=ok,
            status=response.status_code,
            latency_ms=round(elapsed, 1),
            error=error,
            content_type=content_type[:80],
            bytes=len(response.content),
        )
    except httpx.TimeoutException:
        return ProbeSample(target="", url=url, ok=False, error=f"timeout after {timeout:g}s")
    except httpx.HTTPError as error:
        return ProbeSample(target="", url=url, ok=False, error=f"{type(error).__name__}: {error}")


async def probe_service(
    client: httpx.AsyncClient,
    record: ServiceRecord,
    config: ProbeConfig,
    semaphore: asyncio.Semaphore | None = None,
) -> ProbeOutcome:
    """Probe one service in place: fills ``record.probes``/``probe_stats``/PAY-02."""
    outcome = ProbeOutcome()
    semaphore = semaphore or asyncio.Semaphore(config.concurrency)

    callable_operations = safe_probe_operations(record.operations)
    targets = callable_operations[: config.max_operations]
    if not record.operations:
        outcome.notes.append("no operation could be extracted from the published specs")
    elif not targets:
        outcome.notes.append("no safely callable operation (all need inputs, signatures or a body)")
    if len(callable_operations) > len(targets):
        outcome.notes.append(f"{len(callable_operations) - len(targets)} safe operation(s) skipped by --max-operations")

    async def run(target: str, url: str, method: str = "GET") -> ProbeSample:
        async with semaphore:
            sample = await _call(client, url, method, config.timeout)
            sample.target = target
            return sample

    tasks = [run(f"{op.operation_id}", op.url) for op in targets for _ in range(config.samples)]
    samples = await asyncio.gather(*tasks) if tasks else []
    outcome.samples = list(samples)

    # Prove that signed operations do not answer unauthenticated callers.
    gated_ops = [op for op in record.operations if op.auth == "signed" and op.method in ("GET", "HEAD")][
        : config.max_gated_checks
    ]
    gated_tasks = [run(f"{op.operation_id} (unsigned)", op.url, op.method) for op in gated_ops]
    if gated_tasks:
        outcome.gated = list(await asyncio.gather(*gated_tasks))

    if config.probe_balance:
        if record.balance_url:
            sample = await run("gamma:balance", record.balance_url)
            # A balance endpoint legitimately answers 401/402/403 (signature or
            # payment required) or 422 (needs a hotkey query parameter).  Those
            # prove the endpoint exists and enforces its contract; 404/5xx do not.
            gated = sample.status in (400, 401, 402, 403, 422)
            ok = sample.ok or gated
            detail = (
                f"HTTP {sample.status} (gated, as expected)" if gated
                else (f"{sample.status} in {sample.latency_ms:.0f} ms" if sample.ok else sample.error)
            )
            record.add_check(
                "PAY-02", "The Gamma balance endpoint answers JSON", "minor", 2, ok, detail
            )
        else:
            record.add_check(
                "PAY-02", "The Gamma balance endpoint answers JSON", "minor", 2, False,
                "no balance URL declared",
            )

    record.probes = outcome.samples
    record.gated_checks = outcome.gated
    record.probe_stats = summarise(outcome.samples)
    record.runtime_note = "; ".join(outcome.notes)

    # Advertised vs actual: an operation declared open that answers 401/403 is
    # not open, and every caller following the document will break.
    challenged = sorted({s.target for s in outcome.samples if s.status in (401, 403)})
    if challenged:
        record.upsert_check(
            "RUN-01",
            "Operations declared open are reachable without credentials",
            "major",
            0,
            False,
            "answered 401/403: " + ", ".join(challenged[:6]),
        )
    elif outcome.samples:
        record.upsert_check(
            "RUN-01",
            "Operations declared open are reachable without credentials",
            "major",
            0,
            True,
            f"{len(outcome.samples)} unsigned call(s) answered",
        )
    return outcome


async def probe_all(
    records: list[ServiceRecord], config: ProbeConfig
) -> dict[str, ProbeOutcome]:
    """Probe every record concurrently, with one shared connection pool."""
    semaphore = asyncio.Semaphore(config.concurrency)
    limits = httpx.Limits(max_connections=config.concurrency * 2, max_keepalive_connections=config.concurrency)
    outcomes: dict[str, ProbeOutcome] = {}
    async with httpx.AsyncClient(verify=True, limits=limits, http2=False) as client:
        async def one(record: ServiceRecord) -> None:
            outcomes[record.key] = await probe_service(client, record, config, semaphore)

        await asyncio.gather(*(one(record) for record in records if record.operations or record.balance_url))
    return outcomes
