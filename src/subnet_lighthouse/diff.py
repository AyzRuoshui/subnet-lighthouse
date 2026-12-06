"""Snapshot diffing: what changed since the last scan?

Keyed by ``(netuid, hotkey)`` so a service that changes URL is still the same
publisher.  A service whose score moves by 5 points or more is a regression or
an improvement; latency regressions are reported separately because a service
can stay "green" while getting three times slower.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Snapshot


@dataclass
class Change:
    key: str
    netuid: int
    name: str
    url: str
    kind: str  # new | vanished | improved | degraded | unchanged
    score_before: float | None = None
    score_after: float | None = None
    latency_before: float | None = None
    latency_after: float | None = None
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "netuid": self.netuid,
            "name": self.name,
            "url": self.url,
            "kind": self.kind,
            "score_before": self.score_before,
            "score_after": self.score_after,
            "latency_before": self.latency_before,
            "latency_after": self.latency_after,
            "detail": self.detail,
        }


@dataclass
class Diff:
    changes: list[Change] = field(default_factory=list)
    before: str = ""
    after: str = ""

    def regressions(self) -> list[Change]:
        return [c for c in self.changes if c.kind in ("degraded", "vanished")]

    def summary(self) -> dict[str, int]:
        out = {"new": 0, "vanished": 0, "improved": 0, "degraded": 0, "unchanged": 0}
        for change in self.changes:
            out[change.kind] = out.get(change.kind, 0) + 1
        return out


def diff_snapshots(before: Snapshot, after: Snapshot, threshold: float = 5.0) -> Diff:
    old = {service.key: service for service in before.services}
    new = {service.key: service for service in after.services}
    diff = Diff(before=before.generated_at, after=after.generated_at)

    for key in sorted(set(old) | set(new)):
        previous, current = old.get(key), new.get(key)
        if previous and not current:
            diff.changes.append(
                Change(key, previous.netuid, previous.name or previous.url, previous.url,
                       "vanished", previous.score, None, previous.probe_stats.p95_ms, None,
                       "service is no longer published on chain")
            )
            continue
        if current and not previous:
            diff.changes.append(
                Change(key, current.netuid, current.name or current.url, current.url,
                       "new", None, current.score, None, current.probe_stats.p95_ms,
                       "newly published service")
            )
            continue
        assert previous and current
        delta = current.score - previous.score
        before_p95, after_p95 = previous.probe_stats.p95_ms, current.probe_stats.p95_ms
        detail = f"score {previous.score:.0f} -> {current.score:.0f}"
        if before_p95 and after_p95 and after_p95 > before_p95 * 1.3:
            detail += f"; p95 {before_p95:.0f}ms -> {after_p95:.0f}ms"
        if delta >= threshold:
            kind = "improved"
        elif delta <= -threshold:
            kind = "degraded"
        else:
            kind = "unchanged"
        diff.changes.append(
            Change(key, current.netuid, current.name or current.url, current.url, kind,
                   previous.score, current.score, before_p95, after_p95, detail)
        )
    return diff
