"""CI gate: turn a snapshot into an exit code and a list of breached policies."""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Snapshot


@dataclass
class GateResult:
    ok: bool
    breaches: list[str] = field(default_factory=list)
    checked: int = 0

    def to_dict(self) -> dict:
        return {"ok": self.ok, "checked": self.checked, "breaches": self.breaches}


def evaluate(
    snapshot: Snapshot,
    *,
    min_score: float | None = None,
    fail_on: str = "critical",
    max_p95_ms: float | None = None,
    require_probe: bool = False,
    netuids: list[int] | None = None,
) -> GateResult:
    """Return a failing result if any service breaches the configured policy.

    ``fail_on`` is one of ``never|critical|major|minor``; it counts failed
    *conformance checks* of that severity or worse.
    """
    order = {"info": 0, "minor": 1, "major": 2, "critical": 3}
    threshold = {"never": 99, "critical": 3, "major": 2, "minor": 1}.get(fail_on, 3)
    wanted = set(netuids or [])
    result = GateResult(ok=True)

    for record in snapshot.services:
        if wanted and record.netuid not in wanted:
            continue
        result.checked += 1
        label = f"SN{record.netuid} {record.name or record.url} ({record.hotkey[:8]}…)"
        if min_score is not None and record.score < min_score:
            result.breaches.append(f"{label}: score {record.score:.0f} < {min_score:.0f}")
        for check in record.checks:
            if not check.ok and order.get(check.severity, 0) >= threshold:
                result.breaches.append(f"{label}: {check.id} {check.severity} — {check.title}")
        if max_p95_ms is not None and record.probe_stats.p95_ms is not None:
            if record.probe_stats.p95_ms > max_p95_ms:
                result.breaches.append(
                    f"{label}: p95 {record.probe_stats.p95_ms:.0f} ms > {max_p95_ms:.0f} ms"
                )
        if require_probe and not record.probe_stats.samples:
            result.breaches.append(f"{label}: no safe probe could be performed")

    result.ok = not result.breaches
    return result


def junit_xml(snapshot: Snapshot) -> str:
    """A JUnit report so GitHub Actions / GitLab render failures inline."""
    from xml.sax.saxutils import escape

    failures = 0
    cases = []
    for record in snapshot.services:
        for check in record.checks:
            name = f"SN{record.netuid}.{record.hotkey[:8]}.{check.id}"
            if check.ok:
                cases.append(f'    <testcase classname="subnet-lighthouse" name="{escape(name)}"/>')
            else:
                failures += 1
                message = escape(f"{check.title}: {check.detail}")
                cases.append(
                    f'    <testcase classname="subnet-lighthouse" name="{escape(name)}">'
                    f'<failure message="{message}"/></testcase>'
                )
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<testsuite name="subnet-lighthouse" tests="{len(cases)}" failures="{failures}">\n'
        + "\n".join(cases)
        + "\n</testsuite>\n"
    )
