"""Core data model shared by discovery, audit, probing, scoring and reporting.

Everything in this module is JSON-serialisable so a scan can be written to disk,
re-rendered later, diffed against another snapshot, or fed to CI without the
original environment being available.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

Severity = Literal["critical", "major", "minor", "info"]
Grade = Literal["A", "B", "C", "D", "F"]


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class Check:
    """One document-level conformance check."""

    id: str
    title: str
    severity: Severity
    weight: float
    ok: bool
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Operation:
    """A single callable operation extracted from an OpenAPI spec."""

    operation_id: str
    method: str
    path: str
    auth: str  # "open" | "signed"
    summary: str = ""
    required_inputs: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProbeSample:
    """One measured call to an operation (or to the document/balance URL)."""

    target: str
    url: str
    ok: bool
    status: int | None = None
    latency_ms: float | None = None
    error: str = ""
    content_type: str = ""
    bytes: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProbeStats:
    samples: int = 0
    ok: int = 0
    failed: int = 0
    p50_ms: float | None = None
    p95_ms: float | None = None
    min_ms: float | None = None
    max_ms: float | None = None
    status_codes: dict[str, int] = field(default_factory=dict)

    @property
    def success_rate(self) -> float | None:
        if not self.samples:
            return None
        return self.ok / self.samples

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["success_rate"] = self.success_rate
        return data


@dataclass
class ServiceRecord:
    """A service published on chain, audited and (optionally) probed."""

    netuid: int
    hotkey: str
    url: str
    name: str = ""
    description: str = ""
    owner: bool | None = None

    # Document
    document_ok: bool = False
    document_error: str = ""
    publishers: list[dict[str, Any]] = field(default_factory=list)
    specs: list[str] = field(default_factory=list)
    balance_url: str = ""
    docs_url: str = ""
    pricing_url: str = ""
    operations: list[Operation] = field(default_factory=list)
    skipped_operations: int = 0

    # Audit + runtime evidence
    checks: list[Check] = field(default_factory=list)
    probes: list[ProbeSample] = field(default_factory=list)
    probe_stats: ProbeStats = field(default_factory=ProbeStats)
    gated_checks: list[ProbeSample] = field(default_factory=list)

    # Scores
    score: float = 0.0
    grade: Grade = "F"
    subscores: dict[str, float] = field(default_factory=dict)

    # Bookkeeping
    scanned_at: str = field(default_factory=utc_now)
    error: str = ""
    runtime_note: str = ""

    @property
    def key(self) -> str:
        return f"{self.netuid}:{self.hotkey}"

    def add_check(
        self, check_id: str, title: str, severity: Severity, weight: float, ok: bool, detail: str = ""
    ) -> None:
        self.checks.append(Check(check_id, title, severity, weight, ok, detail))

    def upsert_check(
        self, check_id: str, title: str, severity: Severity, weight: float, ok: bool, detail: str = ""
    ) -> None:
        """Add a check, or replace the existing one with the same id."""
        for index, check in enumerate(self.checks):
            if check.id == check_id:
                self.checks[index] = Check(check_id, title, severity, weight, ok, detail)
                return
        self.add_check(check_id, title, severity, weight, ok, detail)

    def failed_checks(self, severity: Severity | None = None) -> list[Check]:
        return [c for c in self.checks if not c.ok and (severity is None or c.severity == severity)]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["probe_stats"]["success_rate"] = self.probe_stats.success_rate
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ServiceRecord":
        payload = dict(data)
        checks = [Check(**c) for c in payload.pop("checks", [])]
        operations = [
            Operation(**{**o, "inputs": o.get("inputs", o.get("required_inputs", []))})
            for o in payload.pop("operations", [])
        ]
        probes = [ProbeSample(**p) for p in payload.pop("probes", [])]
        gated = [ProbeSample(**p) for p in payload.pop("gated_checks", [])]
        stats_raw = payload.pop("probe_stats", {}) or {}
        stats_raw.pop("success_rate", None)
        stats = ProbeStats(**stats_raw)
        record = cls(**payload)
        record.checks = checks
        record.operations = operations
        record.probes = probes
        record.gated_checks = gated
        record.probe_stats = stats
        return record


@dataclass
class SubnetSummary:
    netuid: int
    services: int = 0
    healthy: int = 0  # grade A/B
    degraded: int = 0  # grade C/D
    broken: int = 0  # grade F or no document
    median_score: float = 0.0
    worst: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Snapshot:
    """The full result of one scan; the unit that gets saved, diffed and rendered."""

    network: str = "unknown"
    block: int | None = None
    generated_at: str = field(default_factory=utc_now)
    tool_version: str = "0.1.0"
    services: list[ServiceRecord] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "subnet-lighthouse/snapshot/v1",
            "network": self.network,
            "block": self.block,
            "generated_at": self.generated_at,
            "tool_version": self.tool_version,
            "notes": self.notes,
            "services": [s.to_dict() for s in self.services],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Snapshot":
        return cls(
            network=data.get("network", "unknown"),
            block=data.get("block"),
            generated_at=data.get("generated_at", utc_now()),
            tool_version=data.get("tool_version", "0.1.0"),
            notes=data.get("notes", []),
            services=[ServiceRecord.from_dict(s) for s in data.get("services", [])],
        )

    # ------------------------------------------------------------------ summary

    def subnet_summaries(self) -> list[SubnetSummary]:
        by_netuid: dict[int, list[ServiceRecord]] = {}
        for service in self.services:
            by_netuid.setdefault(service.netuid, []).append(service)
        out: list[SubnetSummary] = []
        for netuid, services in sorted(by_netuid.items()):
            scores = sorted(s.score for s in services)
            median = scores[len(scores) // 2] if scores else 0.0
            if len(scores) % 2 == 0 and scores:
                median = (scores[len(scores) // 2 - 1] + scores[len(scores) // 2]) / 2
            summary = SubnetSummary(
                netuid=netuid,
                services=len(services),
                healthy=sum(1 for s in services if s.grade in ("A", "B")),
                degraded=sum(1 for s in services if s.grade in ("C", "D")),
                broken=sum(1 for s in services if s.grade == "F"),
                median_score=round(median, 1),
            )
            worst = sorted(services, key=lambda s: s.score)[:3]
            summary.worst = [f"{s.hotkey[:8]}… ({s.score:.0f})" for s in worst if s.score < 70]
            out.append(summary)
        return out

    def overall(self) -> dict[str, Any]:
        total = len(self.services)
        if not total:
            return {"services": 0, "mean_score": 0.0, "median_score": 0.0, "healthy_pct": 0.0,
                    "critical_findings": 0, "probed": 0}
        scores = sorted(s.score for s in self.services)
        median = scores[len(scores) // 2]
        return {
            "services": total,
            "mean_score": round(sum(scores) / total, 1),
            "median_score": round(median, 1),
            "healthy_pct": round(100 * sum(1 for s in self.services if s.grade in ("A", "B")) / total, 1),
            "critical_findings": sum(len(s.failed_checks("critical")) for s in self.services),
            "probed": sum(1 for s in self.services if s.probe_stats.samples),
        }
