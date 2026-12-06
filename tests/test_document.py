import httpx
import pytest

from subnet_lighthouse.document import (
    DocumentError,
    check_url,
    extract_operations,
    is_private_host,
    load_service_document,
    load_spec,
    safe_probe_operations,
)

DOC = {
    "name": "demo",
    "description": "x" * 120,
    "publishers": [{"netuid": 7, "hotkey": "5F74XGivtcYHShWybigRAuqFzdUqp4XxwK6G29rsfT6WNBDs"}],
    "services": [{"type": "openapi", "endpoint": "https://example.com/openapi.json"}],
    "payments": [{"type": "gamma", "signature": "btauth/1", "balance": "/balance"}],
    "docs": "https://example.com/docs",
}

SPEC = {
    "openapi": "3.1.0",
    "info": {"title": "demo", "version": "1"},
    "servers": [{"url": "https://api.example.com"}],
    "components": {"securitySchemes": {"btauth": {"type": "apiKey", "in": "header", "name": "X-Bittensor-Signature"}}},
    "paths": {
        "/status": {"get": {"operationId": "status", "summary": "Status", "responses": {"200": {"description": "ok"}}}},
        "/jobs": {
            "post": {
                "operationId": "createJob",
                "summary": "Create job",
                "security": [{"btauth": []}],
                "requestBody": {"required": True, "content": {}},
                "responses": {"200": {"description": "ok"}},
            }
        },
        "/open": {"get": {"summary": "Open endpoint", "security": [], "responses": {"200": {"description": "ok"}}}},
    },
}


def test_private_hosts_are_detected():
    assert is_private_host("127.0.0.1")
    assert is_private_host("localhost")
    assert is_private_host("10.1.2.3")
    assert is_private_host("192.168.1.1")
    assert is_private_host("::1")
    assert not is_private_host("api.chutes.ai")


def test_check_url_enforces_https_unless_local():
    with pytest.raises(DocumentError):
        check_url("http://example.com/x")
    assert check_url("https://example.com/x") == "https://example.com/x"
    assert check_url("http://127.0.0.1:8000/x", "spec", allow_local=True)


def test_parse_document_fields():
    from subnet_lighthouse.document import parse_service_document

    document = parse_service_document("https://example.com/services.json", "https://example.com/services.json", DOC)
    assert document.name == "demo"
    assert document.publishers[0].netuid == 7
    assert document.spec_urls == ["https://example.com/openapi.json"]
    assert document.balance_url == "https://example.com/balance"
    assert document.publisher_for(7, DOC["publishers"][0]["hotkey"])


def test_missing_publisher_is_reported():
    from subnet_lighthouse.document import parse_service_document

    document = parse_service_document("https://x/s.json", "https://x/s.json", {"services": DOC["services"]})
    assert any("publishers" in error for error in document.errors)


def test_extract_operations_auth_and_ids():
    operations = extract_operations(SPEC, "https://example.com/openapi.json")
    by_id = {op.operation_id: op for op in operations}
    assert by_id["status"].auth == "open"
    assert by_id["createJob"].auth == "signed"
    assert by_id["createJob"].required_inputs == ["body"]
    assert "GET /open" in by_id  # falls back to METHOD path
    assert by_id["GET /open"].auth == "open"


def test_safe_probe_selection_skips_mutating_calls():
    operations = extract_operations(SPEC, "https://example.com/openapi.json")
    safe = safe_probe_operations(operations)
    assert [op.operation_id for op in safe] == ["status", "GET /open"]


def test_optional_auth_is_open_for_probing():
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "x", "version": "1"},
        "servers": [{"url": "https://x"}],
        "components": {"securitySchemes": {"btauth": {"type": "apiKey", "in": "header", "name": "X-Bittensor-Signature"}}},
        "paths": {"/x": {"get": {"operationId": "x", "security": [{"btauth": []}, {}]}}},
    }
    operations = extract_operations(spec, "https://x/openapi.json")
    assert operations[0].auth == "optional"


async def test_load_document_and_spec(fleet):
    entry = fleet.services[0]  # healthy
    async with httpx.AsyncClient() as client:
        document = await load_service_document(client, entry["url"], allow_local=True)
        spec = await load_spec(client, document.spec_urls[0], allow_local=True)
    assert document.name == "mock-healthy"
    assert spec.version == "3.1.0"
    assert len(spec.operations) == 3
    assert all(op.auth == "open" for op in spec.operations)


async def test_broken_document_raises(fleet):
    entry = fleet.services[3]  # broken-doc
    async with httpx.AsyncClient() as client:
        with pytest.raises(DocumentError):
            await load_service_document(client, entry["url"], allow_local=True)
