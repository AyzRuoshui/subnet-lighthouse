from subnet_lighthouse.diff import diff_snapshots
from subnet_lighthouse.models import ProbeStats, ServiceRecord, Snapshot


def _snapshot(*records):
    return Snapshot(network="test", services=list(records))


def _record(key_hotkey="5F74", score=90, p95=100):
    record = ServiceRecord(netuid=1, hotkey=key_hotkey, url="https://x", name=key_hotkey)
    record.score = score
    record.probe_stats = ProbeStats(samples=1, ok=1, p95_ms=p95)
    return record


def test_diff_detects_new_vanished_and_changes():
    before = _snapshot(_record("keep", 90), _record("gone", 80), _record("better", 60), _record("worse", 90))
    after = _snapshot(_record("keep", 91), _record("better", 80), _record("worse", 50), _record("new", 70))
    diff = diff_snapshots(before, after)
    kinds = {change.key: change.kind for change in diff.changes}
    assert kinds["1:gone"] == "vanished"
    assert kinds["1:new"] == "new"
    assert kinds["1:better"] == "improved"
    assert kinds["1:worse"] == "degraded"
    assert kinds["1:keep"] == "unchanged"
    assert len(diff.regressions()) == 2


def test_diff_reports_latency_regression_in_detail():
    before = _snapshot(_record("x", 90, 100))
    after = _snapshot(_record("x", 90, 400))
    diff = diff_snapshots(before, after)
    assert "p95" in diff.changes[0].detail
