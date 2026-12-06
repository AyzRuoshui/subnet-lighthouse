"""A local fleet of mock subnet services, for tests and offline demos.

Each service speaks the same document + OpenAPI shape as a real publisher, but
behaves differently on purpose:

    8811 healthy      fast, valid document, three open GET operations
    8812 slow         same, but every operation takes ~1.2 s
    8813 flaky        every operation fails with HTTP 503 half the time
    8814 broken-doc   /services.json is not JSON
    8815 no-payment   valid document, but no Gamma payment entry
    8816 auth-only    every operation requires btauth/1; unsigned calls get 401
    8817 no-publisher valid document with an empty `publishers` list
    8818 bad-spec     points at a spec URL that returns 404

Run ``python examples/mock_fleet.py`` to serve the fleet and print a registry.
"""

from __future__ import annotations

import json
import random
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOTKEYS = [
    "5F74XGivtcYHShWybigRAuqFzdUqp4XxwK6G29rsfT6WNBDs",
    "5HEo565WAy4Dbq3Sv271SAi7syBSofyfhhwRNjFNSM2gP9M2",
    "5DhaPqfFpVZQm8fWZ6cRkK6yWq9pQxv1oGmZ3nJc7bYtV2rL",
    "5GrwvaEF5zXb26Fz9rcQpDWS57CtERHpNehXCPcNoHGKutQY",
    "5FHneW46xGXgs5mUiveU4sbTyGBzmstUspZC92UhjJM694ty",
    "5FLSigC9HGRKVhB9FiEo4Y3koPsNmBmLJbpXg2mp1hXcS59Y",
    "5DAAnrj7VHTznn2AWBemMuyBwZWs6FNFjdyVXUeYum3PTXFy",
    "5HGjWAeFDfFCWPsjFQdVV2Msvz2XtMktvgocEZcCj68kUMaw",
]

SCENARIOS = [
    ("healthy", {"netuid": 999, "hotkey": HOTKEYS[0]}),
    ("slow", {"netuid": 999, "hotkey": HOTKEYS[1]}),
    ("flaky", {"netuid": 999, "hotkey": HOTKEYS[2]}),
    ("broken-doc", {"netuid": 999, "hotkey": HOTKEYS[3]}),
    ("no-payment", {"netuid": 999, "hotkey": HOTKEYS[4]}),
    ("auth-only", {"netuid": 999, "hotkey": HOTKEYS[5]}),
    ("no-publisher", {"netuid": 999, "hotkey": HOTKEYS[6]}),
    ("bad-spec", {"netuid": 999, "hotkey": HOTKEYS[7]}),
]


def _document(scenario: str, netuid: int, hotkey: str, port: int) -> dict:
    document = {
        "name": f"mock-{scenario}",
        "description": (
            f"A deterministic mock service ({scenario}) used by Subnet Lighthouse tests. "
            "It exposes three open GET operations so the prober has something safe to call."
        ),
        "publishers": [] if scenario == "no-publisher" else [{"netuid": netuid, "hotkey": hotkey}],
        "services": [
            {
                "type": "openapi",
                "endpoint": f"http://127.0.0.1:{port}/openapi.json"
                if scenario != "bad-spec"
                else f"http://127.0.0.1:{port}/missing-openapi.json",
            }
        ],
        "payments": [] if scenario == "no-payment" else [
            {"type": "gamma", "signature": "btauth/1", "balance": f"http://127.0.0.1:{port}/gamma/balance"}
        ],
        "docs": f"http://127.0.0.1:{port}/docs",
        "pricing": f"http://127.0.0.1:{port}/pricing.json",
    }
    return document


def _spec(scenario: str, port: int) -> dict:
    security = [{"btauth": []}] if scenario == "auth-only" else []
    spec = {
        "openapi": "3.1.0",
        "info": {"title": f"mock-{scenario}", "version": "1.0.0"},
        "servers": [{"url": f"http://127.0.0.1:{port}"}],
        "components": {
            "securitySchemes": {
                "btauth": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-Bittensor-Signature",
                }
            }
        } if scenario == "auth-only" else {},
        "paths": {},
    }
    for path, summary in (
        ("/v1/status", "Service status"),
        ("/v1/models", "List available models"),
        ("/v1/ping", "Ping"),
    ):
        spec["paths"][path] = {
            "get": {
                "operationId": path.strip("/").replace("/", "-"),
                "summary": summary,
                "security": security,
                "responses": {"200": {"description": "ok"}},
            }
        }
    return spec


class Handler(BaseHTTPRequestHandler):
    server_version = "MockFleet/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep test output clean
        pass

    def _send(self, status: int, payload: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, value: object) -> None:
        self._send(status, json.dumps(value).encode())

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        scenario = self.server.scenario
        port = self.server.server_address[1]

        if self.path == "/services.json":
            if scenario == "broken-doc":
                self._send(200, b'{"name": "broken", "publishers": [}', "application/json")
            else:
                self._json(200, _document(scenario, self.server.netuid, self.server.hotkey, port))
            return

        if self.path == "/openapi.json":
            self._json(200, _spec(scenario, port))
            return

        if self.path in ("/docs", "/pricing.json"):
            self._json(200, {"ok": True})
            return

        if self.path == "/gamma/balance":
            self._json(200, {"balance": 250, "unit": "gamma"})
            return

        if self.path.startswith("/v1/"):
            if scenario == "slow":
                time.sleep(1.2)
            if scenario == "flaky":
                self.server.counter = getattr(self.server, "counter", 0) + 1
                if self.server.counter % 2 == 0:
                    self._json(503, {"error": "temporarily unavailable"})
                    return
            if scenario == "auth-only":
                self._json(401, {"error": "X-Bittensor-Signature required"})
                return
            self._json(200, {"path": self.path, "ok": True})
            return

        self._json(404, {"error": "not found"})


@dataclass
class Fleet:
    servers: list
    registry: dict

    @property
    def services(self) -> list[dict]:
        return self.registry["services"]

    def stop(self) -> None:
        for server in self.servers:
            server.shutdown()
            server.server_close()


def start_fleet(host: str = "127.0.0.1") -> Fleet:
    servers = []
    services = []
    for scenario, meta in SCENARIOS:
        server = ThreadingHTTPServer((host, 0), Handler)
        server.daemon_threads = True
        server.scenario = scenario  # type: ignore[attr-defined]
        server.netuid = meta["netuid"]  # type: ignore[attr-defined]
        server.hotkey = meta["hotkey"]  # type: ignore[attr-defined]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append(server)
        services.append(
            {
                "netuid": meta["netuid"],
                "hotkey": meta["hotkey"],
                "url": f"http://{host}:{server.server_address[1]}/services.json",
                "name": f"mock-{scenario}",
            }
        )
    return Fleet(servers=servers, registry={"network": "mock-fleet", "services": services})


def main() -> None:
    fleet = start_fleet()
    path = Path("examples/mock-registry.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fleet.registry, indent=2), encoding="utf-8")
    print(f"mock fleet running · registry written to {path}")
    for service in fleet.services:
        print(f"  {service['name']:<14} {service['url']}")
    print("Ctrl-C to stop")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        fleet.stop()


if __name__ == "__main__":
    main()
