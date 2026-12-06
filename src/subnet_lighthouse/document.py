"""Fetch and understand a Bittensor *service document*.

A subnet publishes, on chain, a URL to a JSON document shaped like::

    {
      "name": "blockmachine",
      "description": "...",
      "publishers": [{"netuid": 19, "hotkey": "5F74..."}],
      "services": [{"type": "openapi", "endpoint": "https://.../openapi.json"}],
      "payments": [{"type": "gamma", "signature": "btauth/1", "balance": "https://.../balance"}],
      "docs": "https://...", "pricing": "https://..."
    }

The document points at one or more OpenAPI specs; the operations in those specs
are what validators and users actually call.  This module turns that chain of
documents into a flat list of :class:`Operation` objects and raises precise,
human-readable errors when any hop is unusable.
"""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
import yaml

from .models import Operation

USER_AGENT = "subnet-lighthouse/0.1 (+https://github.com/AyzRuoshui/subnet-lighthouse)"
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_SPEC_BYTES = 8 * 1024 * 1024

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")


class DocumentError(Exception):
    """A service document or one of its specs cannot be used."""


def is_private_host(host: str) -> bool:
    """True for loopback, link-local, private ranges and obvious local names."""
    host = (host or "").strip("[]").lower()
    if not host:
        return True
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def check_url(url: str, what: str = "url", allow_local: bool = False) -> str:
    """Validate a URL the way the Bittensor service protocol does."""
    if not isinstance(url, str) or not url:
        raise DocumentError(f"{what} is missing")
    if not url.isascii() or any(ch.isspace() or not ch.isprintable() for ch in url):
        raise DocumentError(f"{what} {url!r} is not a plain URL")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - raises ValueError on a malformed port
    except ValueError:
        raise DocumentError(f"{what} {url!r} is not a plain URL") from None
    if parts.username or parts.password or not host:
        raise DocumentError(f"{what} {url!r} is not a plain URL")
    if not allow_local and is_private_host(host):
        raise DocumentError(f"{what} {url!r} is not a public host")
    if parts.scheme == "https" or (allow_local and parts.scheme == "http"):
        return url
    raise DocumentError(f"{what} {url!r} must be https")


def _as_text(value: Any, limit: int = 2000) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _json_object(text: bytes, url: str, what: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except (ValueError, UnicodeDecodeError) as error:
        raise DocumentError(f"{what} at {url} is not JSON ({error})") from None
    if not isinstance(value, dict):
        raise DocumentError(f"{what} at {url} is not a JSON object")
    return value


@dataclass
class Publisher:
    netuid: int
    hotkey: str


@dataclass
class ServiceDocument:
    url: str
    final_url: str
    name: str = ""
    description: str = ""
    publishers: list[Publisher] = field(default_factory=list)
    spec_urls: list[str] = field(default_factory=list)
    balance_url: str = ""
    docs_url: str = ""
    pricing_url: str = ""
    payments: list[dict[str, Any]] = field(default_factory=list)
    services: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def publisher_for(self, netuid: int, hotkey: str) -> Publisher | None:
        for publisher in self.publishers:
            if publisher.netuid == netuid and publisher.hotkey == hotkey:
                return publisher
        return None


@dataclass
class Spec:
    url: str
    version: str = ""
    title: str = ""
    operations: list[Operation] = field(default_factory=list)
    error: str = ""
    auth_schemes: list[str] = field(default_factory=list)
    has_btauth: bool = False


async def fetch_bytes(
    client: httpx.AsyncClient,
    url: str,
    what: str,
    allow_local: bool = False,
    limit: int = MAX_DOCUMENT_BYTES,
) -> tuple[bytes, str, str]:
    """GET ``url`` and return ``(body, final_url, content_type)``."""
    checked = check_url(url, what, allow_local)
    response = await client.get(
        checked,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/yaml;q=0.9"},
        timeout=httpx.Timeout(15.0),
        follow_redirects=True,
    )
    if response.status_code >= 400:
        raise DocumentError(f"{what} at {url} returned HTTP {response.status_code}")
    body = response.content
    if len(body) > limit:
        raise DocumentError(f"{what} at {url} is larger than {limit} bytes")
    final_url = str(response.url)
    # Redirects are fine for an unsigned read, but the destination must be legal.
    check_url(final_url, f"{what} redirect target", allow_local)
    return body, final_url, response.headers.get("content-type", "")


def parse_service_document(url: str, final_url: str, raw: dict[str, Any], allow_local: bool = False) -> ServiceDocument:
    document = ServiceDocument(url=url, final_url=final_url, raw=raw)
    document.name = _as_text(raw.get("name"), 200)
    document.description = _as_text(raw.get("description"), 4000)
    document.docs_url = _as_text(raw.get("docs"))
    document.pricing_url = _as_text(raw.get("pricing"))

    publishers_raw = _as_list(raw.get("publishers"))
    if not publishers_raw:
        document.errors.append("document has no `publishers` list")
    for entry in publishers_raw:
        if not isinstance(entry, dict):
            document.errors.append("`publishers` contains a non-object entry")
            continue
        netuid, hotkey = entry.get("netuid"), entry.get("hotkey")
        if type(netuid) is not int or not (0 <= netuid <= 65535):
            document.errors.append(f"publisher has invalid netuid: {netuid!r}")
            continue
        if not isinstance(hotkey, str) or not (40 <= len(hotkey) <= 48):
            document.errors.append("publisher has an invalid hotkey")
            continue
        document.publishers.append(Publisher(netuid, hotkey))

    document.payments = [p for p in _as_list(raw.get("payments")) if isinstance(p, dict)]
    for payment in document.payments:
        if payment.get("type") == "gamma" and payment.get("signature") == "btauth/1":
            balance = payment.get("balance")
            if isinstance(balance, str) and balance:
                try:
                    document.balance_url = check_url(urljoin(final_url, balance), "gamma balance", allow_local)
                except DocumentError as error:
                    document.errors.append(str(error))
                break

    document.services = [s for s in _as_list(raw.get("services")) if isinstance(s, dict)]
    for service in document.services:
        if service.get("type") not in ("openapi", "http"):
            document.errors.append(f"service type {service.get('type')!r} is not openapi/http")
            continue
        spec = service.get("spec")
        if not isinstance(spec, str):
            spec = service.get("openapi")
        if not isinstance(spec, str) and service.get("type") == "openapi":
            spec = service.get("endpoint")
        if not isinstance(spec, str):
            document.errors.append("an openapi service names no spec")
            continue
        try:
            spec_url = urljoin(final_url, spec)
            check_url(spec_url, "spec", allow_local)
        except DocumentError as error:
            document.errors.append(str(error))
            continue
        if spec_url not in document.spec_urls:
            document.spec_urls.append(spec_url)
    return document


async def load_service_document(
    client: httpx.AsyncClient, url: str, allow_local: bool = False
) -> ServiceDocument:
    body, final_url, _ = await fetch_bytes(client, url, "service document", allow_local)
    raw = _json_object(body, url, "service document")
    return parse_service_document(url, final_url, raw, allow_local)


async def load_spec(
    client: httpx.AsyncClient, url: str, allow_local: bool = False
) -> Spec:
    spec = Spec(url=url)
    try:
        body, final_url, content_type = await fetch_bytes(
            client, url, "OpenAPI spec", allow_local, MAX_SPEC_BYTES
        )
    except (DocumentError, httpx.HTTPError) as error:
        spec.error = str(error)
        return spec
    try:
        if "yaml" in content_type or url.lower().endswith((".yaml", ".yml")):
            data = yaml.safe_load(body)
        else:
            try:
                data = json.loads(body)
            except (ValueError, UnicodeDecodeError):
                data = yaml.safe_load(body)
    except Exception as error:  # noqa: BLE001 - any parser failure is a spec failure
        spec.error = f"spec at {url} cannot be parsed: {error}"
        return spec
    if not isinstance(data, dict):
        spec.error = f"spec at {url} is not an object"
        return spec
    spec.version = str(data.get("openapi") or data.get("swagger") or "")
    spec.title = _as_text((data.get("info") or {}).get("title"), 200)
    if not spec.version:
        spec.error = f"spec at {url} declares neither `openapi` nor `swagger`"
        return spec
    schemes = _security_schemes(data)
    spec.auth_schemes = sorted(schemes)
    spec.has_btauth = any(_is_btauth(schemes, name) for name in schemes)
    spec.operations = extract_operations(data, final_url, allow_local)
    if not spec.operations:
        spec.error = f"spec at {url} exposes no callable operations"
    return spec


def _security_schemes(spec: dict[str, Any]) -> dict[str, Any]:
    components = spec.get("components") or {}
    schemes = components.get("securitySchemes") if isinstance(components, dict) else None
    if not isinstance(schemes, dict):
        schemes = spec.get("securityDefinitions") if isinstance(spec.get("securityDefinitions"), dict) else {}
    return schemes or {}


def _is_btauth(schemes: dict[str, Any], name: str) -> bool:
    scheme = schemes.get(name) or {}
    if not isinstance(scheme, dict):
        return False
    header = str(scheme.get("name", "")).lower()
    return (
        "btauth" in name.lower()
        or "bittensor" in name.lower()
        or "x-bittensor-signature" in header
    )


def _auth_for(operation: dict[str, Any], spec: dict[str, Any], schemes: dict[str, Any]) -> str:
    requirement = operation.get("security", spec.get("security"))
    if requirement is None or requirement == []:
        return "open"
    if not isinstance(requirement, list):
        return "signed"
    alternatives = [alternative for alternative in requirement if isinstance(alternative, dict)]
    if any(not alternative for alternative in alternatives):
        return "optional"
    for alternative in alternatives:
        if all(_is_btauth(schemes, str(name)) for name in alternative):
            return "signed"
    return "signed"


def _server_base(spec: dict[str, Any], spec_url: str, *overrides: Any) -> str:
    # OpenAPI allows `servers` at the operation, path and document level; the
    # narrowest one wins.  Chutes relies on this: its root server is
    # api.chutes.ai, but the inference spec overrides it per path.
    for override in overrides:
        if isinstance(override, dict):
            servers = override.get("servers")
            if isinstance(servers, list) and servers:
                first = servers[0]
                if isinstance(first, dict) and isinstance(first.get("url"), str):
                    return urljoin(spec_url, first["url"])
    servers = spec.get("servers")
    if isinstance(servers, list) and servers:
        first = servers[0]
        if isinstance(first, dict) and isinstance(first.get("url"), str):
            return urljoin(spec_url, first["url"])
    if isinstance(spec.get("host"), str):  # Swagger 2.0
        scheme = (spec.get("schemes") or ["https"])[0]
        return f"{scheme}://{spec['host']}{spec.get('basePath') or ''}"
    parts = urlsplit(spec_url)
    return f"{parts.scheme}://{parts.netloc}"


def extract_operations(spec: dict[str, Any], spec_url: str, allow_local: bool = False) -> list[Operation]:
    """Flatten an OpenAPI 3.x / Swagger 2.0 spec into callable operations."""
    schemes = _security_schemes(spec)
    operations: list[Operation] = []
    seen_ids: set[str] = set()
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        return operations
    for path, item in paths.items():
        if not isinstance(item, dict) or not isinstance(path, str):
            continue
        for method in HTTP_METHODS:
            operation = item.get(method)
            if not isinstance(operation, dict):
                continue
            operation_id = operation.get("operationId")
            if not isinstance(operation_id, str) or not operation_id or operation_id in seen_ids:
                operation_id = f"{method.upper()} {path}"
            if operation_id in seen_ids:
                continue
            seen_ids.add(operation_id)
            required: list[str] = []
            inputs: list[str] = []
            for parameter in _as_list(operation.get("parameters")) + _as_list(item.get("parameters")):
                if isinstance(parameter, dict) and isinstance(parameter.get("name"), str):
                    inputs.append(parameter["name"])
                    if parameter.get("required"):
                        required.append(parameter["name"])
            body = operation.get("requestBody")
            if isinstance(body, dict):
                inputs.append("body")
                if body.get("required"):
                    required.append("body")
            base = _server_base(spec, spec_url, operation, item)
            try:
                url = urljoin(base.rstrip("/") + "/", path.lstrip("/"))
                check_url(url, "operation url", allow_local)
            except DocumentError:
                url = ""
            operations.append(
                Operation(
                    operation_id=operation_id,
                    method=method.upper(),
                    path=path,
                    auth=_auth_for(operation, spec, schemes),
                    summary=_as_text(operation.get("summary") or operation.get("description"), 300),
                    required_inputs=sorted(set(required)),
                    inputs=sorted(set(inputs)),
                    url=url,
                )
            )
    return operations


def safe_probe_operations(operations: list[Operation]) -> list[Operation]:
    """Operations Lighthouse may call without credentials, money or side effects.

    Only GET/HEAD, only open or optional auth, and only operations that declare
    no parameters and no body at all.  A missing required input is obvious; the
    subtle trap is an *optional* parameter: calling ``balance`` without
    ``?hotkey=`` returns 422 and looks like a service failure when it is really
    the prober guessing.  Lighthouse never guesses.
    """
    return [
        op
        for op in operations
        if op.method in ("GET", "HEAD") and op.auth in ("open", "optional") and not op.inputs and op.url
    ]


_SS58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{47,48}$")


def looks_like_ss58(value: str) -> bool:
    return bool(_SS58.match(value or "")) and len(value) <= 48
