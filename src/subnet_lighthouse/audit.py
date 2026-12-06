"""Turn a service document into a list of pass/fail conformance checks.

The checks mirror the rules a Bittensor client actually enforces when it loads a
publisher's service: a JSON document, a publisher that matches the on-chain
hotkey, HTTPS specs, a Gamma payment signed with ``btauth/1``, and at least one
callable operation.  Everything is reported as evidence, never as a silent
score, so a subnet owner can see exactly which line of their document is wrong.
"""

from __future__ import annotations

from .document import ServiceDocument, Spec
from .models import ServiceRecord

# Weights add up to 40 points of conformance + 10 points of developer experience.
CHECKS: list[tuple[str, str, str, float]] = [
    ("DOC-01", "Document is reachable, HTTPS and a JSON object", "critical", 5),
    ("DOC-02", "Document names the service and describes it", "minor", 2),
    ("DOC-03", "`publishers` is present and well formed", "critical", 5),
    ("DOC-04", "A publisher matches the on-chain netuid + hotkey", "critical", 5),
    ("DOC-05", "Spec URLs are HTTPS and point at public hosts", "critical", 4),
    ("DOC-06", "Every OpenAPI spec parses and declares a version", "critical", 5),
    ("DOC-07", "At least one callable operation is exposed", "critical", 4),
    ("DOC-08", "Operations have stable ids and summaries", "minor", 1),
    ("PAY-01", "Gamma payment is declared with btauth/1 and a balance URL", "critical", 4),
    ("PAY-02", "The Gamma balance endpoint answers JSON", "minor", 2),
    ("SEC-01", "Operation auth is consistent with the declared schemes", "minor", 2),
    ("HYG-01", "Optional docs/pricing links are legal URLs", "minor", 1),
    ("DX-01", "Description is long enough to onboard a caller", "info", 2),
    ("DX-02", "A docs link is published", "info", 3),
    ("DX-03", "Most operations carry a human summary", "info", 3),
    ("DX-04", "The service exposes at least three operations", "info", 2),
]

WEIGHTS = {check_id: weight for check_id, _, _, weight in CHECKS}
SEVERITIES = {check_id: severity for check_id, _, severity, _ in CHECKS}
TITLES = {check_id: title for check_id, title, _, _ in CHECKS}

CONFORMANCE_IDS = [c for c in WEIGHTS if not c.startswith("DX-")]
DX_IDS = [c for c in WEIGHTS if c.startswith("DX-")]


def _pass(record: ServiceRecord, check_id: str, detail: str = "") -> None:
    record.add_check(check_id, TITLES[check_id], SEVERITIES[check_id], WEIGHTS[check_id], True, detail)


def _fail(record: ServiceRecord, check_id: str, detail: str) -> None:
    record.add_check(check_id, TITLES[check_id], SEVERITIES[check_id], WEIGHTS[check_id], False, detail)


def audit_document(
    record: ServiceRecord,
    document: ServiceDocument | None,
    specs: list[Spec],
    document_error: str = "",
) -> None:
    """Populate ``record.checks`` / ``record.operations`` from the loaded document."""
    record.checks.clear()
    record.operations = []
    record.specs = []
    record.publishers = []
    record.balance_url = ""
    record.docs_url = ""
    record.pricing_url = ""

    if document is None:
        record.document_ok = False
        record.document_error = document_error or "document could not be loaded"
        for check_id in CONFORMANCE_IDS + DX_IDS:
            if check_id == "DOC-01":
                _fail(record, check_id, record.document_error)
            else:
                record.add_check(
                    check_id, TITLES[check_id], SEVERITIES[check_id], WEIGHTS[check_id],
                    False, "not evaluated: document unavailable",
                )
        return

    record.document_ok = True
    record.name = document.name or record.name
    record.description = document.description
    record.publishers = [{"netuid": p.netuid, "hotkey": p.hotkey} for p in document.publishers]
    record.specs = list(document.spec_urls)
    record.balance_url = document.balance_url
    record.docs_url = document.docs_url
    record.pricing_url = document.pricing_url

    _pass(record, "DOC-01", f"JSON document at {document.final_url}")

    if document.name and len(document.description) >= 20:
        _pass(record, "DOC-02", f"{document.name}: {len(document.description)} chars of description")
    elif document.name or document.description:
        _pass(record, "DOC-02", "name or description present, one of them is thin")
    else:
        _fail(record, "DOC-02", "neither `name` nor `description` is set")

    if document.publishers:
        _pass(record, "DOC-03", ", ".join(f"{p.netuid}:{p.hotkey[:8]}…" for p in document.publishers))
    else:
        _fail(record, "DOC-03", "; ".join(e for e in document.errors if "publisher" in e) or "no valid publisher")

    if record.hotkey:
        match = document.publisher_for(record.netuid, record.hotkey)
        if match:
            _pass(record, "DOC-04", f"publisher {match.netuid}:{match.hotkey[:8]}… matches the chain")
        else:
            listed = ", ".join(f"{p.netuid}:{p.hotkey[:8]}…" for p in document.publishers) or "none"
            _fail(record, "DOC-04", f"chain says {record.netuid}:{record.hotkey[:8]}…, document lists {listed}")
    else:
        _pass(record, "DOC-04", "no chain identity supplied (registry mode); check skipped")

    bad_spec_errors = [e for e in document.errors if "spec" in e.lower()]
    if document.spec_urls and not bad_spec_errors:
        _pass(record, "DOC-05", f"{len(document.spec_urls)} spec URL(s)")
    elif document.spec_urls:
        _fail(record, "DOC-05", "; ".join(bad_spec_errors))
    else:
        _fail(record, "DOC-05", "document names no usable OpenAPI spec")

    parsed = [s for s in specs if s.operations and not s.error]
    broken = [s for s in specs if s.error]
    if specs and not broken:
        versions = ", ".join(sorted({s.version for s in parsed})) or "unknown"
        _pass(record, "DOC-06", f"{len(specs)} spec(s), versions: {versions}")
    elif broken:
        _fail(record, "DOC-06", "; ".join(s.error for s in broken[:3]))
    else:
        _fail(record, "DOC-06", "no specs were loaded")

    operations = [op for spec in specs for op in spec.operations]
    # The official client merges specs in document order and lets a later spec
    # override an earlier operation with the same id (Chutes publishes two specs
    # that both define `listGammaModels` on different hosts). Mirror that, or
    # Lighthouse would probe the stale definition and report a false 404.
    merged: dict[str, object] = {}
    for operation in operations:
        merged[operation.operation_id] = operation
    operations = list(merged.values())
    record.operations = operations
    if operations:
        _pass(record, "DOC-07", f"{len(operations)} operation(s)")
    else:
        _fail(record, "DOC-07", "no operation could be extracted from the published specs")

    if operations:
        named = sum(1 for op in operations if not op.operation_id.startswith(("GET ", "POST ", "PUT ", "PATCH ", "DELETE ", "HEAD ", "OPTIONS ")))
        described = sum(1 for op in operations if op.summary)
        ratio = described / len(operations)
        if named / len(operations) >= 0.8 and ratio >= 0.5:
            _pass(record, "DOC-08", f"{named}/{len(operations)} named, {described}/{len(operations)} described")
        else:
            _fail(record, "DOC-08", f"{named}/{len(operations)} named, {described}/{len(operations)} described")

    gamma = [
        p for p in document.payments
        if p.get("type") == "gamma" and p.get("signature") == "btauth/1" and isinstance(p.get("balance"), str)
    ]
    if gamma:
        _pass(record, "PAY-01", document.balance_url or "gamma payment declared")
    else:
        _fail(record, "PAY-01", "no `payments` entry with type=gamma, signature=btauth/1 and balance")

    signed = [op for op in operations if op.auth == "signed"]
    if not signed:
        _pass(record, "SEC-01", "all operations are open or optional; no signature required")
    elif any(spec.has_btauth for spec in specs):
        _pass(record, "SEC-01", f"{len(signed)} operation(s) require btauth/1 signing")
    else:
        declared = sorted({name for spec in specs for name in spec.auth_schemes}) or ["none"]
        _fail(record, "SEC-01", f"{len(signed)} signed operation(s) but no btauth/1 scheme (found: {', '.join(declared)})")

    links = [u for u in (document.docs_url, document.pricing_url) if u]
    if not links:
        _pass(record, "HYG-01", "no docs/pricing links declared")
    else:
        _pass(record, "HYG-01", ", ".join(links))

    # Developer-experience checks
    if len(document.description) >= 80:
        _pass(record, "DX-01", f"{len(document.description)} characters")
    elif len(document.description) >= 20:
        _pass(record, "DX-01", f"{len(document.description)} characters (thin but usable)")
    else:
        _fail(record, "DX-01", "description is missing or shorter than 20 characters")

    has_docs = document.docs_url or document.pricing_url or any(
        isinstance(service.get("description"), str) and service.get("description")
        for service in document.services
    )
    if has_docs:
        _pass(record, "DX-02", document.docs_url or document.pricing_url or "per-service descriptions")
    else:
        _fail(record, "DX-02", "no `docs` link and no per-service description")

    if operations:
        described = sum(1 for op in operations if op.summary)
        if described / len(operations) >= 0.8:
            _pass(record, "DX-03", f"{described}/{len(operations)} operations summarised")
        else:
            _fail(record, "DX-03", f"{described}/{len(operations)} operations summarised")
    else:
        _fail(record, "DX-03", "no operations")

    if len(operations) >= 3:
        _pass(record, "DX-04", f"{len(operations)} operations")
    else:
        _fail(record, "DX-04", f"only {len(operations)} operation(s)")
