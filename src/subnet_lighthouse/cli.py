"""The `subnet-lighthouse` command line.

    subnet-lighthouse scan --network finney --netuid 19 --samples 3
    subnet-lighthouse scan --registry examples/registry.json --allow-local
    subnet-lighthouse diff old.json new.json
    subnet-lighthouse gate snapshot.json --min-score 80 --fail-on major
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .badge import badge_svg
from .diff import diff_snapshots
from .discovery import DiscoveryError, from_chain, from_registry, from_url
from .gate import evaluate, junit_xml
from .models import Snapshot
from .probe import ProbeConfig
from .report import write_reports
from .scan import run_scan

app = typer.Typer(
    add_completion=False,
    help="Reliability, conformance and SLA auditing for Bittensor subnet services.",
    no_args_is_help=True,
)
console = Console()


def _load(path: str) -> Snapshot:
    return Snapshot.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _print_table(snapshot: Snapshot) -> None:
    table = Table(title=f"Subnet Lighthouse · {snapshot.network}", show_lines=False)
    table.add_column("netuid", justify="right")
    table.add_column("grade", justify="center")
    table.add_column("score", justify="right")
    table.add_column("service", overflow="fold")
    table.add_column("ops", justify="right")
    table.add_column("p95", justify="right")
    table.add_column("first failure", overflow="fold")
    colours = {"A": "green", "B": "green", "C": "yellow", "D": "dark_orange", "F": "red"}
    for record in snapshot.services:
        failures = record.failed_checks()
        first = f"{failures[0].id} {failures[0].title}" if failures else "—"
        p95 = f"{record.probe_stats.p95_ms:.0f} ms" if record.probe_stats.p95_ms else "—"
        table.add_row(
            str(record.netuid),
            f"[{colours.get(record.grade, 'white')}]{record.grade}[/]",
            f"{record.score:.0f}",
            record.name or record.url,
            str(len(record.operations)),
            p95,
            first,
        )
    console.print(table)
    overall = snapshot.overall()
    console.print(
        f"[bold]{overall['services']}[/] services · mean [bold]{overall['mean_score']:.0f}[/] · "
        f"[bold]{overall['healthy_pct']:.0f}%[/] grade A/B · "
        f"[bold red]{overall['critical_findings']}[/] critical findings · "
        f"{overall['probed']} probed live"
    )


def _print_breaches(result) -> None:
    if result.ok:
        console.print("[green]gate passed[/] — no policy breaches")
        return
    console.print(f"[red]gate failed[/] — {len(result.breaches)} breach(es)")
    for breach in result.breaches[:40]:
        console.print(f"  [red]✗[/] {breach}")
    if len(result.breaches) > 40:
        console.print(f"  … {len(result.breaches) - 40} more")


@app.command()
def scan(
    network: str = typer.Option("finney", help="finney, test, local, or a ws:// endpoint."),
    netuid: list[int] = typer.Option(None, "--netuid", "-n", help="Limit to one or more subnets."),
    registry: str = typer.Option(None, help="Read services from a registry JSON instead of chain."),
    url: str = typer.Option(None, help="Audit a single service document URL."),
    allow_local: bool = typer.Option(False, help="Allow http:// and private hosts (local fleets, localnet)."),
    probe: bool = typer.Option(True, "--probe/--no-probe", help="Run safe live probes."),
    samples: int = typer.Option(2, min=1, max=20, help="Samples per operation."),
    timeout: float = typer.Option(10.0, min=1.0, max=60.0, help="Per-request timeout (seconds)."),
    concurrency: int = typer.Option(8, min=1, max=64),
    max_operations: int = typer.Option(3, min=1, max=20, help="Safe operations probed per service."),
    out: Path = typer.Option(Path("lighthouse-report"), help="Report directory."),
    formats: str = typer.Option("html,json,md", help="Comma-separated: html,json,md,junit."),
    diff_against: Path = typer.Option(None, help="Diff the new snapshot against an older JSON snapshot."),
    min_score: float = typer.Option(None, help="Fail the gate if any service scores below this."),
    fail_on: str = typer.Option("critical", help="never|minor|major|critical"),
    max_p95: float = typer.Option(None, help="Fail the gate if any p95 exceeds this many ms."),
    require_probe: bool = typer.Option(False, help="Fail the gate if a service cannot be safely probed."),
    badge: Path = typer.Option(None, help="Write an SVG badge to this path."),
) -> None:
    """Discover, audit, probe and report on published subnet services."""
    try:
        if url:
            discovery = from_url(url)
        elif registry:
            discovery = from_registry(registry)
        else:
            discovery = asyncio.run(from_chain(network, netuid or None))
    except (DiscoveryError, OSError, ValueError) as error:
        console.print(f"[red]discovery failed:[/] {error}")
        raise typer.Exit(2) from None

    if not discovery.records:
        console.print("[yellow]no services found[/] — nothing is published for this selection")
        raise typer.Exit(0)

    config = ProbeConfig(
        samples=samples,
        concurrency=concurrency,
        timeout=timeout,
        max_operations=max_operations,
        allow_local=allow_local,
    )
    snapshot = asyncio.run(
        run_scan(discovery, allow_local=allow_local, probe=config, do_probe=probe)
    )
    snapshot.tool_version = __version__

    _print_table(snapshot)

    diff = None
    if diff_against:
        diff = diff_snapshots(_load(str(diff_against)), snapshot)
        summary = diff.summary()
        console.print(
            f"diff: [green]+{summary.get('new', 0)} new[/] · "
            f"[red]-{summary.get('vanished', 0)} vanished[/] · "
            f"[green]{summary.get('improved', 0)} improved[/] · "
            f"[red]{summary.get('degraded', 0)} degraded[/]"
        )

    formats_set = {f.strip().lower() for f in formats.split(",") if f.strip()}
    written = write_reports(snapshot, out, formats_set | {"json"}, diff=diff)
    if "junit" in formats_set:
        junit_path = Path(out) / "lighthouse-junit.xml"
        junit_path.write_text(junit_xml(snapshot), encoding="utf-8")
        written["junit"] = junit_path
    for kind, path in written.items():
        console.print(f"  {kind:<5} → [cyan]{path}[/]")

    if badge:
        badge.parent.mkdir(parents=True, exist_ok=True)
        badge.write_text(badge_svg(snapshot), encoding="utf-8")
        console.print(f"  badge → [cyan]{badge}[/]")

    if min_score is not None or max_p95 is not None or require_probe or fail_on != "never":
        result = evaluate(
            snapshot,
            min_score=min_score,
            fail_on=fail_on,
            max_p95_ms=max_p95,
            require_probe=require_probe,
        )
        _print_breaches(result)
        if not result.ok:
            raise typer.Exit(1)


@app.command()
def report(
    snapshot: Path = typer.Argument(..., help="A lighthouse JSON snapshot."),
    out: Path = typer.Option(Path("lighthouse-report")),
    formats: str = typer.Option("html,json,md"),
) -> None:
    """Re-render reports from a saved snapshot, without touching the network."""
    data = _load(str(snapshot))
    formats_set = {f.strip().lower() for f in formats.split(",") if f.strip()}
    for kind, path in write_reports(data, out, formats_set).items():
        console.print(f"  {kind:<5} → [cyan]{path}[/]")


@app.command()
def diff(before: Path, after: Path) -> None:
    """Compare two snapshots and show what changed."""
    result = diff_snapshots(_load(str(before)), _load(str(after)))
    table = Table(title="Snapshot diff")
    table.add_column("change")
    table.add_column("netuid", justify="right")
    table.add_column("service", overflow="fold")
    table.add_column("detail", overflow="fold")
    colours = {"new": "cyan", "vanished": "red", "improved": "green", "degraded": "red", "unchanged": "dim"}
    for change in result.changes:
        if change.kind == "unchanged":
            continue
        table.add_row(
            f"[{colours[change.kind]}]{change.kind}[/]", str(change.netuid), change.name, change.detail
        )
    console.print(table)
    summary = result.summary()
    console.print(
        f"new {summary.get('new', 0)} · vanished {summary.get('vanished', 0)} · "
        f"improved {summary.get('improved', 0)} · degraded {summary.get('degraded', 0)}"
    )
    if result.regressions():
        raise typer.Exit(1)


@app.command()
def gate(
    snapshot: Path = typer.Argument(...),
    min_score: float = typer.Option(None),
    fail_on: str = typer.Option("critical"),
    max_p95: float = typer.Option(None),
    require_probe: bool = typer.Option(False),
    netuid: list[int] = typer.Option(None, "--netuid", "-n"),
) -> None:
    """Fail (exit 1) when a snapshot violates policy — designed for CI."""
    result = evaluate(
        _load(str(snapshot)),
        min_score=min_score,
        fail_on=fail_on,
        max_p95_ms=max_p95,
        require_probe=require_probe,
        netuids=netuid or None,
    )
    _print_breaches(result)
    if not result.ok:
        raise typer.Exit(1)


@app.command()
def badge(
    snapshot: Path = typer.Argument(...),
    out: Path = typer.Option(Path("lighthouse-badge.svg")),
    netuid: int = typer.Option(None),
) -> None:
    """Write an SVG score badge."""
    svg = badge_svg(_load(str(snapshot)), netuid=netuid)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8")
    console.print(f"badge → [cyan]{out}[/]")


@app.command()
def version() -> None:
    """Print the version."""
    console.print(__version__)


if __name__ == "__main__":
    app()
