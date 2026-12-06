import json

from subnet_lighthouse.discovery import from_registry
from subnet_lighthouse.gate import evaluate
from subnet_lighthouse.probe import ProbeConfig
from subnet_lighthouse.report import render_html, render_markdown, write_reports
from subnet_lighthouse.models import Snapshot
from subnet_lighthouse.scan import run_scan


async def test_full_scan_against_mock_fleet(registry_file):
    discovery = from_registry(registry_file)
    snapshot = await run_scan(
        discovery,
        allow_local=True,
        probe=ProbeConfig(samples=2, timeout=5, concurrency=8),
        do_probe=True,
    )
    by_name = {record.name: record for record in snapshot.services}
    assert len(by_name) == 8

    healthy = by_name["mock-healthy"]
    assert healthy.grade in ("A", "B")
    assert healthy.probe_stats.samples >= 6
    assert healthy.probe_stats.success_rate == 1.0
    assert healthy.score >= 85

    slow = by_name["mock-slow"]
    assert slow.probe_stats.p95_ms and slow.probe_stats.p95_ms >= 1000
    assert slow.subscores["latency"] < 20

    flaky = by_name["mock-flaky"]
    assert flaky.probe_stats.success_rate is not None
    assert flaky.probe_stats.success_rate < 1.0
    assert flaky.score < healthy.score

    broken = by_name["mock-broken-doc"]
    assert broken.grade == "F"
    assert broken.document_ok is False
    assert any(check.id == "DOC-01" and not check.ok for check in broken.checks)

    no_payment = by_name["mock-no-payment"]
    assert any(check.id == "PAY-01" and not check.ok for check in no_payment.checks)

    no_publisher = by_name["mock-no-publisher"]
    assert any(check.id == "DOC-03" and not check.ok for check in no_publisher.checks)
    assert no_publisher.grade == "F"

    bad_spec = by_name["mock-bad-spec"]
    assert any(check.id == "DOC-06" and not check.ok for check in bad_spec.checks)

    auth_only = by_name["mock-auth-only"]
    assert auth_only.gated_checks, "signed operations must be challenged without credentials"
    assert all(not sample.ok for sample in auth_only.gated_checks)
    assert all(sample.status in (401, 402, 403) for sample in auth_only.gated_checks)

    assert snapshot.block is None
    assert snapshot.overall()["services"] == 8
    assert snapshot.subnet_summaries()[0].netuid == 999


async def test_reports_are_written_and_round_trip(registry_file, tmp_path):
    discovery = from_registry(registry_file)
    snapshot = await run_scan(discovery, allow_local=True, probe=ProbeConfig(samples=1, timeout=5))
    html = render_html(snapshot)
    assert "Subnet Lighthouse" in html
    assert "mock-healthy" in html
    markdown = render_markdown(snapshot)
    assert "| netuid |" in markdown

    paths = write_reports(snapshot, tmp_path, ("html", "json", "md"))
    assert set(paths) == {"html", "json", "md"}
    data = json.loads(paths["json"].read_text())
    restored = Snapshot.from_dict(data)
    assert len(restored.services) == 8
    assert restored.services[0].checks


async def test_gate_fails_on_broken_services(registry_file):
    discovery = from_registry(registry_file)
    snapshot = await run_scan(discovery, allow_local=True, probe=ProbeConfig(samples=1, timeout=5))
    result = evaluate(snapshot, min_score=80, fail_on="critical")
    assert not result.ok
    assert any("score" in breach for breach in result.breaches)
    assert any("DOC-01" in breach or "DOC-03" in breach for breach in result.breaches)
