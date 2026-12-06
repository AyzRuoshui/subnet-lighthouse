from subnet_lighthouse.gate import evaluate, junit_xml
from subnet_lighthouse.models import ProbeStats, ServiceRecord, Snapshot


def _snapshot():
    record = ServiceRecord(netuid=3, hotkey="5F74", url="https://x", name="x")
    record.score = 72
    record.add_check("DOC-01", "doc", "critical", 5, True)
    record.add_check("DOC-04", "publisher", "critical", 5, False, "mismatch")
    record.probe_stats = ProbeStats(samples=2, ok=2, p95_ms=1500)
    return Snapshot(network="test", services=[record])


def test_gate_passes_when_thresholds_are_loose():
    result = evaluate(_snapshot(), min_score=60, fail_on="never", max_p95_ms=2000)
    assert result.ok


def test_gate_fails_on_critical_check():
    result = evaluate(_snapshot(), fail_on="critical")
    assert not result.ok
    assert any("DOC-04" in breach for breach in result.breaches)


def test_gate_fails_on_score_and_latency():
    result = evaluate(_snapshot(), min_score=80, fail_on="never", max_p95_ms=1000)
    assert not result.ok
    assert len(result.breaches) == 2


def test_gate_require_probe():
    snapshot = _snapshot()
    snapshot.services[0].probe_stats = ProbeStats()
    result = evaluate(snapshot, fail_on="never", require_probe=True)
    assert not result.ok


def test_junit_is_well_formed():
    xml = junit_xml(_snapshot())
    assert xml.startswith("<?xml")
    assert 'failures="1"' in xml
    assert "DOC-04" in xml
