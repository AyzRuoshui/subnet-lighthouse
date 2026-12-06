from subnet_lighthouse.models import Check, ProbeStats, ServiceRecord
from subnet_lighthouse.scoring import grade_for, latency_points, score_record


def _record(**checks_ok):
    record = ServiceRecord(netuid=1, hotkey="5F74XGivtcYHShWybigRAuqFzdUqp4XxwK6G29rsfT6WNBDs", url="https://x")
    record.add_check("DOC-01", "doc", "critical", 5, checks_ok.get("DOC-01", True))
    record.add_check("DOC-02", "name", "minor", 2, True)
    record.add_check("DOC-03", "publishers", "critical", 5, checks_ok.get("DOC-03", True))
    record.add_check("DOC-04", "match", "critical", 5, True)
    record.add_check("DOC-05", "specs", "major", 4, True)
    record.add_check("DOC-06", "parse", "major", 5, True)
    record.add_check("DOC-07", "ops", "major", 4, True)
    record.add_check("DOC-08", "named", "minor", 1, True)
    record.add_check("PAY-01", "gamma", "major", 4, True)
    record.add_check("PAY-02", "balance", "minor", 2, True)
    record.add_check("SEC-01", "auth", "minor", 2, True)
    record.add_check("HYG-01", "links", "minor", 1, True)
    record.add_check("DX-01", "desc", "info", 2, True)
    record.add_check("DX-02", "docs", "info", 3, True)
    record.add_check("DX-03", "summaries", "info", 3, True)
    record.add_check("DX-04", "breadth", "info", 2, True)
    return record


def test_latency_curve_is_monotonic():
    values = [latency_points(x) for x in (50, 300, 800, 1500, 4000, 20000)]
    assert values == sorted(values, reverse=True)
    assert latency_points(50) == 20
    assert latency_points(20000) == 0
    assert 17 < latency_points(300) < 20


def test_grade_boundaries():
    assert grade_for(90) == "A"
    assert grade_for(89.9) == "B"
    assert grade_for(80) == "B"
    assert grade_for(79.9) == "C"
    assert grade_for(60) == "D"
    assert grade_for(59.9) == "F"


def test_perfect_document_without_probes_renormalises_to_100():
    record = _record()
    score_record(record)
    assert record.score == 100
    assert record.grade == "A"
    assert record.subscores["probed"] == 0


def test_probes_add_availability_and_latency():
    record = _record()
    record.probe_stats = ProbeStats(samples=10, ok=10, failed=0, p95_ms=50)
    score_record(record)
    assert record.score == 100
    assert record.subscores["availability"] == 30


def test_failed_probes_reduce_score():
    record = _record()
    record.probe_stats = ProbeStats(samples=10, ok=5, failed=5, p95_ms=3000)
    score_record(record)
    assert record.subscores["availability"] == 4.0
    assert record.score < 80


def test_critical_failure_caps_score():
    record = _record(**{"DOC-03": False})
    record.probe_stats = ProbeStats(samples=4, ok=4, failed=0, p95_ms=100)
    score_record(record)
    assert record.score <= 55
    assert record.grade == "F"


def test_checks_are_serialisable():
    record = _record()
    payload = record.to_dict()
    assert payload["checks"][0]["id"] == "DOC-01"
    restored = ServiceRecord.from_dict(payload)
    assert restored.checks[0].title == "doc"


def test_slow_p95_caps_grade():
    record = _record()
    record.probe_stats = ProbeStats(samples=4, ok=4, failed=0, p95_ms=6000)
    score_record(record)
    assert record.score <= 79.9
    assert record.grade in ("C", "D", "F")

    record = _record()
    record.probe_stats = ProbeStats(samples=4, ok=4, failed=0, p95_ms=9000)
    score_record(record)
    assert record.score <= 69.9
