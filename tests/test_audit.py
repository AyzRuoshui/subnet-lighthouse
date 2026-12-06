from subnet_lighthouse.audit import audit_document
from subnet_lighthouse.document import parse_service_document
from subnet_lighthouse.document import Spec
from subnet_lighthouse.models import Operation, ProbeStats, ServiceRecord
from subnet_lighthouse.scoring import score_record

HOTKEY = "5F74XGivtcYHShWybigRAuqFzdUqp4XxwK6G29rsfT6WNBDs"

RAW = {
    "name": "demo",
    "description": "A demo service that does demo things for demo callers, with enough words.",
    "publishers": [{"netuid": 7, "hotkey": HOTKEY}],
    "services": [{"type": "openapi", "endpoint": "https://example.com/openapi.json"}],
    "payments": [{"type": "gamma", "signature": "btauth/1", "balance": "https://example.com/balance"}],
    "docs": "https://example.com/docs",
}


def _record():
    return ServiceRecord(netuid=7, hotkey=HOTKEY, url="https://example.com/services.json")


def _document(raw=RAW):
    return parse_service_document("https://example.com/services.json", "https://example.com/services.json", raw)


def _spec(operations=None, has_btauth=False):
    if operations is None:
        operations = [
            Operation("status", "GET", "/status", "open", "Service status", [], [], "https://example.com/status"),
            Operation("models", "GET", "/models", "open", "List models", [], [], "https://example.com/models"),
            Operation("ping", "GET", "/ping", "open", "Ping", [], [], "https://example.com/ping"),
        ]
    return Spec(url="https://example.com/openapi.json", version="3.1.0", title="demo", operations=operations, has_btauth=has_btauth)


def test_clean_document_passes_all_checks():
    record = _record()
    audit_document(record, _document(), [_spec()])
    failed = record.failed_checks()
    assert failed == []
    record.probe_stats = ProbeStats(samples=2, ok=2, failed=0, p95_ms=50)
    score_record(record)
    assert record.score == 100


def test_publisher_mismatch_is_critical():
    record = _record()
    record.hotkey = "5HEo565WAy4Dbq3Sv271SAi7syBSofyfhhwRNjFNSM2gP9M2"
    audit_document(record, _document(), [_spec()])
    assert any(c.id == "DOC-04" and not c.ok for c in record.checks)
    score_record(record)
    assert record.grade == "F"


def test_missing_payment_fails():
    raw = dict(RAW)
    raw["payments"] = []
    record = _record()
    audit_document(record, _document(raw), [_spec()])
    assert any(c.id == "PAY-01" and not c.ok for c in record.checks)


def test_no_operations_fails():
    record = _record()
    audit_document(record, _document(), [_spec(operations=[])])
    assert any(c.id == "DOC-07" and not c.ok for c in record.checks)
    assert any(c.id == "DX-04" and not c.ok for c in record.checks)


def test_signed_operations_without_btauth_scheme_fail():
    operations = [Operation("job", "POST", "/jobs", "signed", "Create job", ["body"], ["body"], "https://example.com/jobs")]
    record = _record()
    audit_document(record, _document(), [_spec(operations=operations, has_btauth=False)])
    assert any(c.id == "SEC-01" and not c.ok for c in record.checks)


def test_document_failure_fills_every_check():
    record = _record()
    audit_document(record, None, [], "HTTP 500")
    assert not record.document_ok
    assert len(record.checks) == 16
    assert all(not check.ok for check in record.checks)
    score_record(record)
    assert record.score == 0
    assert record.grade == "F"
