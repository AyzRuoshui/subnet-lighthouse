"""Orchestration: discovery -> document audit -> safe probes -> scores -> snapshot."""

from __future__ import annotations

import asyncio

import httpx

from .audit import audit_document
from .discovery import Discovery, DiscoveryError
from .document import DocumentError, load_service_document, load_spec
from .models import ServiceRecord, Snapshot
from .probe import ProbeConfig, probe_all
from .scoring import score_all

MAX_SPECS_PER_SERVICE = 6


async def _audit_one(
    client: httpx.AsyncClient,
    record: ServiceRecord,
    allow_local: bool,
    semaphore: asyncio.Semaphore,
) -> None:
    async with semaphore:
        try:
            document = await load_service_document(client, record.url, allow_local)
        except (DocumentError, httpx.HTTPError) as error:
            audit_document(record, None, [], f"{type(error).__name__}: {error}")
            return
        except Exception as error:  # noqa: BLE001 - one bad service never stops a scan
            audit_document(record, None, [], f"{type(error).__name__}: {error}")
            return

        specs = []
        for spec_url in document.spec_urls[:MAX_SPECS_PER_SERVICE]:
            try:
                specs.append(await load_spec(client, spec_url, allow_local))
            except Exception as error:  # noqa: BLE001
                from .document import Spec

                broken = Spec(url=spec_url, error=f"{type(error).__name__}: {error}")
                specs.append(broken)
        audit_document(record, document, specs)


async def run_scan(
    discovery: Discovery,
    *,
    allow_local: bool = False,
    probe: ProbeConfig | None = None,
    do_probe: bool = True,
    audit_concurrency: int = 8,
) -> Snapshot:
    if not discovery.records:
        raise DiscoveryError("nothing to scan")

    semaphore = asyncio.Semaphore(audit_concurrency)
    limits = httpx.Limits(max_connections=audit_concurrency * 2, max_keepalive_connections=audit_concurrency)
    async with httpx.AsyncClient(verify=True, limits=limits, http2=False) as client:
        await asyncio.gather(
            *(_audit_one(client, record, allow_local, semaphore) for record in discovery.records)
        )

    if do_probe:
        await probe_all(discovery.records, probe or ProbeConfig(allow_local=allow_local))

    score_all(discovery.records)
    discovery.records.sort(key=lambda r: (r.netuid, -r.score, r.hotkey))
    return Snapshot(
        network=discovery.network,
        block=discovery.block,
        services=discovery.records,
        notes=list(discovery.notes),
    )
