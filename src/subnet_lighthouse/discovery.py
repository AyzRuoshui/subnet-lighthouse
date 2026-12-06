"""Where services come from: the chain, a registry file, or a single URL.

Chain mode uses the official Bittensor SDK (``pip install subnet-lighthouse[chain]``)
and its ``bittensor.services.discover`` helper, so Lighthouse sees exactly the
set of services a validator would see.  Registry mode exists for CI, air-gapped
runs, and local fleets of mock services.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import ServiceRecord


class DiscoveryError(Exception):
    pass


@dataclass
class Discovery:
    network: str = "registry"
    block: int | None = None
    records: list[ServiceRecord] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def from_registry(path: str | Path, network: str = "registry") -> Discovery:
    """Read ``{"services": [{"netuid", "hotkey", "url"}]}`` (a bare list also works)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    entries: Any = raw.get("services") if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        raise DiscoveryError("registry must be a list or an object with a `services` list")
    records: list[ServiceRecord] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("url"), str):
            raise DiscoveryError(f"registry entry #{index} has no `url`")
        try:
            netuid = int(entry.get("netuid", 0))
        except (TypeError, ValueError):
            raise DiscoveryError(f"registry entry #{index} has a non-numeric netuid") from None
        records.append(
            ServiceRecord(
                netuid=netuid,
                hotkey=str(entry.get("hotkey") or ""),
                url=entry["url"],
                name=str(entry.get("name") or ""),
                owner=entry.get("owner"),
            )
        )
    return Discovery(network=raw.get("network", network) if isinstance(raw, dict) else network, records=records)


def from_url(url: str, netuid: int = 0, hotkey: str = "") -> Discovery:
    return Discovery(network="url", records=[ServiceRecord(netuid=netuid, hotkey=hotkey, url=url)])


async def from_chain(network: str = "finney", netuids: list[int] | None = None) -> Discovery:
    """Discover every service published on ``network`` (optionally limited to netuids)."""
    try:
        import bittensor as bt
        from bittensor.services import discover
    except ImportError:
        raise DiscoveryError(
            "chain discovery needs the official SDK: pip install 'subnet-lighthouse[chain]'"
        ) from None

    discovery = Discovery(network=network)
    async with bt.Client(network=network) as client:
        discovery.block = await client.block()
        try:
            published = await discover(client, None)
        except Exception as error:  # noqa: BLE001 - surface a readable message
            raise DiscoveryError(f"chain discovery failed: {error}") from error

    wanted = set(netuids or [])
    seen: set[tuple[int, str]] = set()
    for item in published:
        netuid = int(getattr(item, "netuid", -1))
        if wanted and netuid not in wanted:
            continue
        hotkey = str(getattr(item, "hotkey", ""))
        url = str(getattr(item, "url", ""))
        key = (netuid, hotkey)
        if key in seen:
            continue
        seen.add(key)
        record = ServiceRecord(
            netuid=netuid,
            hotkey=hotkey,
            url=url,
            name=getattr(item, "name", "") or "",
            description=getattr(item, "description", "") or "",
            owner=bool(getattr(item, "owner", False)),
        )
        problem = getattr(item, "problem", "")
        if problem:
            # The SDK already knows the document is unusable; keep the reason, but
            # Lighthouse will still fetch it to produce line-level findings.
            record.error = problem
            discovery.notes.append(f"{netuid}:{hotkey[:8]}… — {problem}")
        discovery.records.append(record)

    if not discovery.records:
        suffix = f" for netuid {sorted(wanted)}" if wanted else ""
        discovery.notes.append(f"no services are published on {network}{suffix}")
    return discovery
