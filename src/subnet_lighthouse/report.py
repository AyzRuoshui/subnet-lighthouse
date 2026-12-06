"""Self-contained HTML, Markdown and machine-readable reports.

The HTML report is a single file with no external assets: it can be attached to
a CI run, published on GitHub Pages, or opened from a laptop on a plane.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Iterable

from .diff import Diff
from .models import ServiceRecord, Snapshot

GRADE_COLORS = {
    "A": "#22c55e",
    "B": "#84cc16",
    "C": "#eab308",
    "D": "#f97316",
    "F": "#ef4444",
}
SEVERITY_COLORS = {
    "critical": "#ef4444",
    "major": "#f97316",
    "minor": "#eab308",
    "info": "#38bdf8",
}


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _grade_badge(grade: str, score: float) -> str:
    color = GRADE_COLORS.get(grade, "#64748b")
    return (
        f'<span class="grade" style="background:{color}1a;color:{color};border:1px solid {color}55">'
        f"{grade} · {score:.0f}</span>"
    )


def _bar(label: str, value: float, maximum: float, color: str) -> str:
    width = 0 if maximum <= 0 else max(0.0, min(100.0, 100 * value / maximum))
    return (
        f'<div class="bar-row"><span class="bar-label">{_e(label)}</span>'
        f'<span class="bar-track"><span class="bar-fill" style="width:{width:.1f}%;background:{color}"></span></span>'
        f'<span class="bar-value">{value:.0f}/{maximum:.0f}</span></div>'
    )


def _service_card(record: ServiceRecord) -> str:
    color = GRADE_COLORS.get(record.grade, "#64748b")
    failed = [c for c in record.checks if not c.ok]
    passed = [c for c in record.checks if c.ok]
    stats = record.probe_stats
    probed = stats.samples > 0
    p95 = f"{stats.p95_ms:.0f} ms" if stats.p95_ms is not None else "—"
    success = f"{100 * stats.success_rate:.0f}%" if stats.success_rate is not None else "—"

    checks_html = "".join(
        f'<tr class="{"fail" if not c.ok else "pass"}">'
        f'<td><code>{_e(c.id)}</code></td>'
        f'<td><span class="sev" style="color:{SEVERITY_COLORS.get(c.severity, "#94a3b8")}">{_e(c.severity)}</span></td>'
        f'<td>{_e(c.title)}</td>'
        f'<td class="detail">{_e(c.detail)}</td></tr>'
        for c in failed + passed
    )

    probe_rows = "".join(
        f'<tr class="{"pass" if p.ok else "fail"}"><td>{_e(p.target)}</td><td>{_e(p.status if p.status is not None else "—")}</td>'
        f'<td>{"" if p.latency_ms is None else f"{p.latency_ms:.0f} ms"}</td><td class="detail">{_e(p.error)}</td></tr>'
        for p in record.probes
    )
    gated_rows = "".join(
        f'<tr class="{"fail" if p.ok else "pass"}"><td>{_e(p.target)}</td><td>{_e(p.status if p.status is not None else "—")}</td>'
        f'<td class="detail">{_e("answered unsigned call" if p.ok else "rejected unsigned call")}</td></tr>'
        for p in record.gated_checks
    )

    ops = ", ".join(op.operation_id for op in record.operations[:8])
    if len(record.operations) > 8:
        ops += f", +{len(record.operations) - 8} more"

    return f"""
<article class="card" data-grade="{_e(record.grade)}">
  <header class="card-head">
    <div>
      <h3>{_e(record.name or record.url)}</h3>
      <p class="muted">netuid {record.netuid} · <code>{_e(record.hotkey or "no hotkey")}</code></p>
      <p class="muted"><a href="{_e(record.url)}" rel="noopener noreferrer">{_e(record.url)}</a></p>
    </div>
    {_grade_badge(record.grade, record.score)}
  </header>

  <div class="bars">
    {_bar("conformance", record.subscores.get("conformance", 0), 40, "#38bdf8")}
    {_bar("developer XP", record.subscores.get("developer_experience", 0), 10, "#a78bfa")}
    {_bar("availability", record.subscores.get("availability", 0), 30, "#22c55e")}
    {_bar("latency", record.subscores.get("latency", 0), 20, "#f59e0b")}
  </div>

  <div class="kpis">
    <div><span class="kpi">{len(record.operations)}</span><span class="kpi-label">operations</span></div>
    <div><span class="kpi">{success}</span><span class="kpi-label">success</span></div>
    <div><span class="kpi">{p95}</span><span class="kpi-label">p95</span></div>
    <div><span class="kpi">{stats.samples if probed else "—"}</span><span class="kpi-label">samples</span></div>
    <div><span class="kpi">{len(failed)}</span><span class="kpi-label">failed checks</span></div>
  </div>

  <details {"open" if record.grade in ("D", "F") else ""}>
    <summary>Conformance checks ({len(passed)} passed / {len(failed)} failed)</summary>
    <table class="checks"><thead><tr><th>id</th><th>severity</th><th>check</th><th>evidence</th></tr></thead>
    <tbody>{checks_html}</tbody></table>
  </details>

  <details>
    <summary>Safe probes ({len(record.probes)})</summary>
    {f'<p class="muted">{_e(record.runtime_note)}</p>' if record.runtime_note else ''}
    <table class="checks"><thead><tr><th>target</th><th>status</th><th>latency</th><th>error</th></tr></thead>
    <tbody>{probe_rows or '<tr><td colspan="4" class="muted">no safely callable operation</td></tr>'}</tbody></table>
    {f'<p class="muted">Signed operations, called without credentials:</p><table class="checks"><tbody>{gated_rows}</tbody></table>' if gated_rows else ''}
  </details>

  <details>
    <summary>Operations</summary>
    <p class="muted">{_e(ops) or "none"}</p>
    <p class="muted">docs: {_e(record.docs_url or "—")} · pricing: {_e(record.pricing_url or "—")} · balance: {_e(record.balance_url or "—")}</p>
  </details>
</article>
"""


def render_html(snapshot: Snapshot, diff: Diff | None = None) -> str:
    overall = snapshot.overall()
    cards = "\n".join(_service_card(record) for record in snapshot.services)
    subnets = snapshot.subnet_summaries()
    subnet_rows = "".join(
        f"<tr><td>{s.netuid}</td><td>{s.services}</td><td>{s.healthy}</td><td>{s.degraded}</td>"
        f"<td>{s.broken}</td><td>{s.median_score:.0f}</td><td class='detail'>{_e(', '.join(s.worst))}</td></tr>"
        for s in subnets
    )
    notes = "".join(f"<li>{_e(n)}</li>" for n in snapshot.notes)

    diff_html = ""
    if diff:
        summary = diff.summary()
        changes = "".join(
            f"<tr><td>{_e(c.kind)}</td><td>{c.netuid}</td><td>{_e(c.name)}</td><td class='detail'>{_e(c.detail)}</td></tr>"
            for c in diff.changes if c.kind != "unchanged"
        )
        diff_html = f"""
<section class="panel">
  <h2>Changes since {_e(diff.before)}</h2>
  <p class="muted">new {summary.get('new', 0)} · degraded {summary.get('degraded', 0)} ·
  improved {summary.get('improved', 0)} · vanished {summary.get('vanished', 0)}</p>
  <table class="checks"><thead><tr><th>change</th><th>netuid</th><th>service</th><th>detail</th></tr></thead>
  <tbody>{changes or '<tr><td colspan="4" class="muted">no changes</td></tr>'}</tbody></table>
</section>"""

    block = f"block {snapshot.block:,}" if snapshot.block else "block unknown"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Subnet Lighthouse — {_e(snapshot.network)}</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #070b14; color: #e2e8f0;
         font: 15px/1.6 ui-sans-serif, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif; }}
  a {{ color: #7dd3fc; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  code {{ font: 12px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; color: #bae6fd; }}
  .wrap {{ max-width: 1120px; margin: 0 auto; padding: 40px 24px 80px; }}
  header.hero {{ display: flex; align-items: flex-end; justify-content: space-between; gap: 24px;
                 border-bottom: 1px solid #1e293b; padding-bottom: 24px; margin-bottom: 24px; }}
  .brand {{ display: flex; align-items: center; gap: 12px; }}
  .brand h1 {{ margin: 0; font-size: 26px; letter-spacing: -0.02em; }}
  .brand p {{ margin: 2px 0 0; color: #94a3b8; font-size: 13px; }}
  .meta {{ text-align: right; color: #94a3b8; font-size: 13px; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 24px 0; }}
  .stat {{ background: #0b1220; border: 1px solid #1e293b; border-radius: 14px; padding: 16px; }}
  .stat b {{ display: block; font-size: 26px; letter-spacing: -0.02em; }}
  .stat span {{ color: #94a3b8; font-size: 12px; text-transform: uppercase; letter-spacing: .08em; }}
  .panel {{ background: #0b1220; border: 1px solid #1e293b; border-radius: 16px; padding: 20px; margin: 24px 0; }}
  .panel h2 {{ margin: 0 0 12px; font-size: 17px; }}
  .card {{ background: #0b1220; border: 1px solid #1e293b; border-radius: 16px; padding: 20px; margin: 16px 0; }}
  .card-head {{ display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; }}
  .card h3 {{ margin: 0 0 4px; font-size: 18px; }}
  .muted {{ color: #94a3b8; font-size: 13px; margin: 4px 0; }}
  .grade {{ font-weight: 700; font-size: 14px; border-radius: 999px; padding: 6px 12px; white-space: nowrap; }}
  .bars {{ margin: 16px 0 8px; display: grid; gap: 6px; }}
  .bar-row {{ display: grid; grid-template-columns: 110px 1fr 64px; align-items: center; gap: 10px; font-size: 12px; color: #94a3b8; }}
  .bar-track {{ height: 7px; background: #111c2f; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ display: block; height: 100%; border-radius: 999px; }}
  .bar-value {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .kpis {{ display: flex; flex-wrap: wrap; gap: 24px; margin: 12px 0 4px; }}
  .kpi {{ display: block; font-size: 18px; font-weight: 600; }}
  .kpi-label {{ color: #94a3b8; font-size: 11px; text-transform: uppercase; letter-spacing: .06em; }}
  details {{ margin-top: 12px; }}
  summary {{ cursor: pointer; color: #cbd5e1; font-size: 13px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 12.5px; }}
  th {{ text-align: left; color: #64748b; font-weight: 600; text-transform: uppercase; font-size: 10.5px;
        letter-spacing: .08em; padding: 6px 8px; border-bottom: 1px solid #1e293b; }}
  td {{ padding: 6px 8px; border-bottom: 1px solid #111c2f; vertical-align: top; }}
  tr.fail td {{ background: #ef44440d; }}
  .pass .sev {{ opacity: .9; }}
  .detail {{ color: #94a3b8; word-break: break-word; }}
  .sev {{ text-transform: uppercase; font-size: 10px; letter-spacing: .06em; }}
  footer {{ margin-top: 40px; color: #64748b; font-size: 12px; border-top: 1px solid #1e293b; padding-top: 20px; }}
  .filters {{ display: flex; gap: 8px; margin: 8px 0 0; }}
  .filters button {{ background: #111c2f; color: #cbd5e1; border: 1px solid #1e293b; border-radius: 999px;
                     padding: 6px 12px; font-size: 12px; cursor: pointer; }}
  .filters button.active {{ background: #1d4ed8; border-color: #1d4ed8; color: white; }}
  @media (max-width: 640px) {{ .card-head {{ flex-direction: column; }} .meta {{ text-align: left; }} }}
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <div class="brand">
      <svg width="34" height="34" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path d="M12 2l2.4 5.2L20 9l-4 4.2.9 5.8-4.9-2.7-4.9 2.7L8 13.2 4 9l5.6-1.8L12 2z" fill="#38bdf8" opacity=".9"/>
      </svg>
      <div>
        <h1>Subnet Lighthouse</h1>
        <p>Reliability &amp; conformance of services published on Bittensor</p>
      </div>
    </div>
    <div class="meta">
      <div><strong>{_e(snapshot.network)}</strong> · {block}</div>
      <div>{_e(snapshot.generated_at)}</div>
      <div>lighthouse {_e(snapshot.tool_version)}</div>
    </div>
  </header>

  <section class="grid">
    <div class="stat"><b>{overall['services']}</b><span>services</span></div>
    <div class="stat"><b>{overall['mean_score']:.0f}</b><span>mean score</span></div>
    <div class="stat"><b>{overall['healthy_pct']:.0f}%</b><span>grade A/B</span></div>
    <div class="stat"><b>{overall['critical_findings']}</b><span>critical findings</span></div>
    <div class="stat"><b>{overall['probed']}</b><span>probed live</span></div>
  </section>

  <section class="panel">
    <h2>Subnets</h2>
    <table><thead><tr><th>netuid</th><th>services</th><th>A/B</th><th>C/D</th><th>F</th><th>median</th><th>needs attention</th></tr></thead>
    <tbody>{subnet_rows or '<tr><td colspan="7" class="muted">no services</td></tr>'}</tbody></table>
    {f'<ul class="muted">{notes}</ul>' if notes else ''}
  </section>

  {diff_html}

  <div class="filters">
    <button class="active" data-filter="all">all</button>
    <button data-filter="AB">A / B</button>
    <button data-filter="CD">C / D</button>
    <button data-filter="F">F</button>
  </div>

  {cards}

  <footer>
    <p><strong>Method.</strong> Every service is read from chain, its document and OpenAPI specs are
    validated, and only GET operations that need no inputs and no signature are called — Lighthouse never
    signs a request, never sends a body, and never spends Gamma credits. Scores: conformance 40,
    developer experience 10, availability 30, latency 20 (renormalised to 100 when a service has no
    safely callable operation).</p>
    <p>Generated by <code>subnet-lighthouse {_e(snapshot.tool_version)}</code>.</p>
  </footer>
</div>
<script>
const buttons = document.querySelectorAll('.filters button');
buttons.forEach(button => button.addEventListener('click', () => {{
  buttons.forEach(b => b.classList.remove('active'));
  button.classList.add('active');
  const filter = button.dataset.filter;
  document.querySelectorAll('.card').forEach(card => {{
    const grade = card.dataset.grade;
    const show = filter === 'all'
      || (filter === 'AB' && ['A','B'].includes(grade))
      || (filter === 'CD' && ['C','D'].includes(grade))
      || (filter === 'F' && grade === 'F');
    card.style.display = show ? '' : 'none';
  }});
}}));
</script>
</body>
</html>
"""


def render_markdown(snapshot: Snapshot) -> str:
    overall = snapshot.overall()
    lines = [
        f"# Subnet Lighthouse — {snapshot.network}",
        "",
        f"_{snapshot.generated_at} · block {snapshot.block or 'unknown'} · "
        f"{overall['services']} services · mean score {overall['mean_score']:.0f}_",
        "",
        "| netuid | service | grade | score | p95 | failed checks |",
        "| ---: | --- | :---: | ---: | ---: | ---: |",
    ]
    for record in snapshot.services:
        p95 = f"{record.probe_stats.p95_ms:.0f} ms" if record.probe_stats.p95_ms else "—"
        name = (record.name or record.url).replace("|", "\\|")
        lines.append(
            f"| {record.netuid} | {name} | {record.grade} | {record.score:.0f} | {p95} | "
            f"{len(record.failed_checks())} |"
        )
    lines += ["", "## Critical findings", ""]
    found = False
    for record in snapshot.services:
        for check in record.failed_checks("critical"):
            found = True
            lines.append(f"- **SN{record.netuid} {record.hotkey[:10]}…** `{check.id}` {check.title} — {check.detail}")
    if not found:
        lines.append("_none_")
    return "\n".join(lines) + "\n"


def write_reports(
    snapshot: Snapshot,
    outdir: str | Path,
    formats: Iterable[str] = ("html", "json", "md"),
    diff: Diff | None = None,
) -> dict[str, Path]:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = snapshot.generated_at.replace(":", "").replace("-", "")[:15]
    written: dict[str, Path] = {}
    formats = set(formats)
    if "json" in formats:
        path = out / f"lighthouse-{stamp}.json"
        path.write_text(json.dumps(snapshot.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        written["json"] = path
    if "html" in formats:
        path = out / f"lighthouse-{stamp}.html"
        path.write_text(render_html(snapshot, diff), encoding="utf-8")
        written["html"] = path
    if "md" in formats:
        path = out / f"lighthouse-{stamp}.md"
        path.write_text(render_markdown(snapshot), encoding="utf-8")
        written["md"] = path
    return written
