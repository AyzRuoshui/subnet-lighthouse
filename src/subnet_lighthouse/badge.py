"""A tiny SVG badge for READMEs and status pages."""

from __future__ import annotations

from .models import Snapshot

COLORS = {"A": "#22c55e", "B": "#84cc16", "C": "#eab308", "D": "#f97316", "F": "#ef4444"}


def badge_svg(snapshot: Snapshot, netuid: int | None = None, label: str = "subnet lighthouse") -> str:
    services = [s for s in snapshot.services if netuid is None or s.netuid == netuid]
    if not services:
        value, color = "no data", "#64748b"
    else:
        worst = min(services, key=lambda s: s.score)
        value = f"{worst.grade} {worst.score:.0f}"
        color = COLORS.get(worst.grade, "#64748b")
    label_width = 8 + 7 * len(label)
    value_width = 12 + 7 * len(value)
    total = label_width + value_width
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="20" role="img" aria-label="{label}: {value}">
  <linearGradient id="s" x2="0" y2="100%"><stop offset="0" stop-color="#bbb" stop-opacity=".1"/><stop offset="1" stop-opacity=".1"/></linearGradient>
  <rect width="{label_width}" height="20" fill="#0f172a" rx="3"/>
  <rect x="{label_width}" width="{value_width}" height="20" fill="{color}" rx="3"/>
  <rect width="{total}" height="20" fill="url(#s)" rx="3"/>
  <g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">
    <text x="6" y="14">{label}</text>
    <text x="{label_width + 6}" y="14" font-weight="bold">{value}</text>
  </g>
</svg>
"""
