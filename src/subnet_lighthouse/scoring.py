"""Transparent scoring: every point is traceable to a check or a measurement.

    conformance  40  document + payment + auth checks (audit.py)
    developer XP 10  description, docs, summaries, breadth
    availability 30  share of successful safe probes
    latency      20  p95 of successful safe probes

When a service cannot be probed safely (every operation is a signed POST, for
example) the two runtime components are dropped and the remaining 50 points are
renormalised to 100, with ``probe_stats.samples == 0`` recorded as evidence.
"""

from __future__ import annotations

from .audit import CONFORMANCE_IDS, DX_IDS, WEIGHTS
from .models import Grade, ServiceRecord

MAX_CONFORMANCE = 40.0
MAX_DX = 10.0
MAX_AVAILABILITY = 30.0
MAX_LATENCY = 20.0


def _ratio(record: ServiceRecord, ids: list[str]) -> tuple[float, float]:
    present = {check.id for check in record.checks}
    scored = [check_id for check_id in ids if check_id in present]
    total = sum(WEIGHTS[i] for i in scored)
    passed = sum(WEIGHTS[c.id] for c in record.checks if c.id in scored and c.ok)
    return passed, total


def latency_points(p95_ms: float | None) -> float:
    if p95_ms is None:
        return 0.0
    points = [(100, 20.0), (300, 18.0), (500, 15.0), (1000, 10.0), (2000, 5.0), (5000, 1.0), (10000, 0.0)]
    if p95_ms <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if p95_ms <= x1:
            return round(y0 + (y1 - y0) * (p95_ms - x0) / (x1 - x0), 2)
    return 0.0


def availability_points(success_rate: float | None) -> float:
    """Half of a service's calls failing is not a B-grade experience."""
    if success_rate is None:
        return 0.0
    points = [(0.0, 0.0), (0.5, 4.0), (0.75, 12.0), (0.90, 22.0), (0.95, 27.0), (1.0, 30.0)]
    if success_rate <= 0:
        return 0.0
    if success_rate >= 1:
        return 30.0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if success_rate <= x1:
            return round(y0 + (y1 - y0) * (success_rate - x0) / (x1 - x0), 2)
    return 30.0


def grade_for(score: float) -> Grade:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def score_record(record: ServiceRecord) -> None:
    passed_c, total_c = _ratio(record, CONFORMANCE_IDS)
    passed_d, total_d = _ratio(record, DX_IDS)
    conformance = MAX_CONFORMANCE * (passed_c / total_c) if total_c else 0.0
    dx = MAX_DX * (passed_d / total_d) if total_d else 0.0

    stats = record.probe_stats
    probed = stats.samples > 0
    if probed:
        availability = availability_points(stats.success_rate)
        latency = latency_points(stats.p95_ms)
        total = conformance + dx + availability + latency
    else:
        availability = 0.0
        latency = 0.0
        total = (conformance + dx) * (100.0 / (MAX_CONFORMANCE + MAX_DX))

    # An A means "verified working", not "looks fine on paper".  A service with
    # operations that cannot be probed safely tops out at a B.
    if not probed and record.operations:
        total = min(total, 85.0)

    # A very slow service is a degraded one, however complete its document.
    if probed and stats.p95_ms:
        if stats.p95_ms > 8000:
            total = min(total, 69.9)
        elif stats.p95_ms > 5000:
            total = min(total, 79.9)

    # A failed critical check means the service cannot be used as published,
    # regardless of how fast or well documented it is.
    critical_failures = record.failed_checks("critical")
    if critical_failures:
        total = min(total, 55.0)

    record.subscores = {
        "conformance": round(conformance, 2),
        "developer_experience": round(dx, 2),
        "availability": round(availability, 2),
        "latency": round(latency, 2),
        "probed": 1.0 if probed else 0.0,
    }
    record.score = round(min(100.0, max(0.0, total)), 1)
    record.grade = grade_for(record.score)


def score_all(records: list[ServiceRecord]) -> None:
    for record in records:
        score_record(record)
