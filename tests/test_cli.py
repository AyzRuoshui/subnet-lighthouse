import json

from typer.testing import CliRunner

from subnet_lighthouse.cli import app
from subnet_lighthouse.models import ServiceRecord, Snapshot


def _write_snapshot(tmp_path, score=90, failed=False):
    record = ServiceRecord(netuid=1, hotkey="5F74", url="https://x", name="demo")
    record.score = score
    record.grade = "A" if score >= 90 else "F"
    record.add_check("DOC-01", "doc", "critical", 5, not failed)
    snapshot = Snapshot(network="test", services=[record])
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(snapshot.to_dict()), encoding="utf-8")
    return path


def test_report_command(tmp_path):
    path = _write_snapshot(tmp_path)
    result = CliRunner().invoke(app, ["report", str(path), "--out", str(tmp_path / "out")])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "out").exists()
    assert list((tmp_path / "out").glob("*.html"))


def test_gate_command_exit_codes(tmp_path):
    path = _write_snapshot(tmp_path, score=40, failed=True)
    runner = CliRunner()
    ok = runner.invoke(app, ["gate", str(path), "--min-score", "10", "--fail-on", "never"])
    assert ok.exit_code == 0
    bad = runner.invoke(app, ["gate", str(path), "--min-score", "80", "--fail-on", "critical"])
    assert bad.exit_code == 1


def test_badge_command(tmp_path):
    path = _write_snapshot(tmp_path)
    out = tmp_path / "badge.svg"
    result = CliRunner().invoke(app, ["badge", str(path), "--out", str(out)])
    assert result.exit_code == 0
    assert "<svg" in out.read_text()
