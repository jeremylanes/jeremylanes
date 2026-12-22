"""Generate a chill, dark-glass 3D isometric contribution skyline SVG.

Harmonized with the profile's midnight-navy, cyan, emerald, and soft-amber
palette: clean modern architectural silhouettes with subtle twinkling windows,
calm water sheen, and gentle ambient motion.

Usage example::

    PYTHONDONTWRITEBYTECODE=1 python3 .github/scripts/skyline.py \\
        --username jeremylanes --output assets/manhattan-skyline.svg
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
import os
import re
import sys
import urllib.request
from xml.sax.saxutils import escape

TILE_W = 30.0
TILE_H = 10.8
ORIGIN_X = 205.0
ORIGIN_Y = 172.0

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        weeks {
          contributionDays {
            date
            contributionCount
            weekday
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class ContributionDay:
    """Single day entry from a GitHub contribution calendar."""

    date: str
    count: int
    weekday: int


def iso_project(week: float, day: float, elevation: float = 0.0) -> tuple[float, float]:
    """Project 3D grid coordinates onto 2D isometric SVG coordinates."""
    x = ORIGIN_X + (week - day) * (TILE_W / 2.0)
    y = ORIGIN_Y + (week + day) * (TILE_H / 2.0) - elevation
    return round(x, 2), round(y, 2)


def _seed(key: str) -> float:
    """Return a deterministic float in ``[0.0, 1.0)`` for ``key``."""
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, "big") / 0xFFFFFFFF


def _pts(coords: list[tuple[float, float]]) -> str:
    """Format 2D points for an SVG polygon ``points`` attribute."""
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)


def fetch_contributions(username: str, token: str | None = None) -> list[list[ContributionDay]]:
    """Fetch a GitHub user's contribution calendar as weekly rows."""
    if token:
        payload = json.dumps(
            {"query": GRAPHQL_QUERY, "variables": {"login": username}}
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=payload,
            headers={
                "Authorization": f"bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "skyline-generator",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw_weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
        return [
            [
                ContributionDay(d["date"], int(d["contributionCount"]), int(d["weekday"]))
                for d in week["contributionDays"]
            ]
            for week in raw_weeks
        ]

    req = urllib.request.Request(
        f"https://github.com/users/{username}/contributions",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        html = resp.read().decode("utf-8", errors="ignore")

    tooltips: dict[str, int] = {}
    for m in re.finditer(r'<tool-tip[^>]*for="([^"]+)"[^>]*>([^<]+)</tool-tip>', html):
        num = re.search(r"(\d+)\s+contribution", m.group(2))
        tooltips[m.group(1)] = int(num.group(1)) if num else 0

    days: list[ContributionDay] = []
    for td in re.finditer(r"<td\b([^>]+)>", html):
        attrs = td.group(1)
        dm = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', attrs)
        if not dm:
            continue
        im = re.search(r'id="([^"]+)"', attrs)
        lm = re.search(r'data-level="(\d+)"', attrs)
        cid = im.group(1) if im else ""
        count = tooltips[cid] if cid in tooltips else (0, 2, 5, 9, 14)[min(int(lm.group(1)) if lm else 0, 4)]
        days.append(ContributionDay(dm.group(1), count, 0))

    days.sort(key=lambda item: item.date)
    return [
        [ContributionDay(d.date, d.count, j) for j, d in enumerate(days[i : i + 7])]
        for i in range(0, len(days), 7)
    ]


def _box(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    left: str,
    right: str,
    top: str,
    stroke: str = "#09101d",
) -> list[str]:
    """Render a clean isometric 3D architectural volume."""
    m = (1.0 - size) / 2.0
    w0, w1, d0, d1 = week + m, week + 1.0 - m, day + m, day + 1.0 - m
    tz = base_z + height
    pn, pe, ps, pw = (
        iso_project(w0, d0, tz),
        iso_project(w1, d0, tz),
        iso_project(w1, d1, tz),
        iso_project(w0, d1, tz),
    )
    be, bs, bw = iso_project(w1, d0, base_z), iso_project(w1, d1, base_z), iso_project(w0, d1, base_z)
    return [
        f'<polygon points="{_pts([pw, ps, bs, bw])}" fill="{left}" stroke="{stroke}" stroke-width="0.45"/>',
        f'<polygon points="{_pts([ps, pe, be, bs])}" fill="{right}" stroke="{stroke}" stroke-width="0.45"/>',
        f'<polygon points="{_pts([pn, pe, ps, pw])}" fill="{top}" stroke="{stroke}" stroke-width="0.45"/>',
    ]


def _slanted(
    week: float,
    day: float,
    size: float,
    base_z: float,
    low_h: float,
    high_h: float,
    left: str,
    right: str,
    roof: str,
) -> list[str]:
    """Render a sleek modern glass tower with a gentle slanted roof."""
    m = (1.0 - size) / 2.0
    w0, w1, d0, d1 = week + m, week + 1.0 - m, day + m, day + 1.0 - m
    pn, pe = iso_project(w0, d0, base_z + high_h), iso_project(w1, d0, base_z + high_h)
    ps, pw = iso_project(w1, d1, base_z + low_h), iso_project(w0, d1, base_z + low_h)
    be, bs, bw = iso_project(w1, d0, base_z), iso_project(w1, d1, base_z), iso_project(w0, d1, base_z)
    return [
        f'<polygon points="{_pts([pw, ps, bs, bw])}" fill="{left}" stroke="#09101d" stroke-width="0.45"/>',
        f'<polygon points="{_pts([ps, pe, be, bs])}" fill="{right}" stroke="#09101d" stroke-width="0.45"/>',
        f'<polygon points="{_pts([pn, pe, ps, pw])}" fill="{roof}" stroke="#09101d" stroke-width="0.45"/>',
    ]


def _windows(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    seed_key: str,
    accent: str,
) -> list[str]:
    """Render sparse, cozy, chill architectural window strips."""
    floors = max(1, int((height - 5.0) // 6.0))
    m = (1.0 - size) / 2.0
    w0, w1, d0, d1 = week + m, week + 1.0 - m, day + m, day + 1.0 - m
    lw0, lw1 = w0 + (w1 - w0) * 0.14, w0 + (w1 - w0) * 0.86
    rd0, rd1 = d0 + (d1 - d0) * 0.14, d0 + (d1 - d0) * 0.86
    out: list[str] = []

    for f in range(floors):
        z0 = base_z + 3.4 + f * 6.0
        z1 = z0 + 2.0
        if z1 >= base_z + height - 2.0:
            break

        rl = _seed(f"{seed_key}-L-{f}")
        rr = _seed(f"{seed_key}-R-{f}")
        if rl > 0.45:
            color = accent if rl > 0.68 else "#f5d08a"
            cls = ' class="twinkle"' if rl > 0.88 else ""
            pts = [iso_project(lw0, d1, z1), iso_project(lw1, d1, z1), iso_project(lw1, d1, z0), iso_project(lw0, d1, z0)]
            out.append(f'<polygon points="{_pts(pts)}" fill="{color}" opacity="0.78"{cls}/>')
        if rr > 0.50:
            color = accent if rr > 0.72 else "#f5d08a"
            pts = [iso_project(w1, rd0, z1), iso_project(w1, rd1, z1), iso_project(w1, rd1, z0), iso_project(w1, rd0, z0)]
            out.append(f'<polygon points="{_pts(pts)}" fill="{color}" opacity="0.56"/>')

    return out


def _render_building(week: int, day: int, entry: ContributionDay, max_count: int) -> list[str]:
    """Render a calm, modern dark-glass architectural lot harmonized with the profile."""
    if entry.count <= 0:
        lot = _box(week, day, 0.84, 0.0, 1.4, "#0d1b26", "#09131c", "#112430", stroke="#09101d")
        if _seed(f"{entry.date}-tree") > 0.55:
            tx, ty = iso_project(week + 0.5, day + 0.5, 2.8)
            lot.append(f'<circle cx="{tx}" cy="{ty}" r="1.9" fill="#00ffa3" opacity="0.32"/>')
        return lot

    ratio = entry.count / max(max_count, 1)
    norm = math.sqrt(ratio)
    variant = int(_seed(f"v-{entry.date}") * 4) % 4
    el: list[str] = []

    # Low-rise calm loft
    if entry.count <= 2 and ratio < 0.22:
        h = 12.0 + norm * 14.0
        el += _box(week, day, 0.80, 0.0, h, "#17243b", "#10192b", "#223657")
        el += _windows(week, day, 0.80, 0.0, h, entry.date, "#7dd3fc")
        return el

    # Mid-rise clean glass tower
    if entry.count <= 5 and ratio < 0.48:
        h = 24.0 + norm * 28.0
        if variant == 0:
            el += _slanted(week, day, 0.80, 0.0, h, h + 10.0, "#192d4a", "#111f36", "#2c4e7a")
            el += _windows(week, day, 0.80, 0.0, h - 2.0, entry.date, "#38bdf8")
        else:
            el += _box(week, day, 0.80, 0.0, h, "#182a45", "#101d30", "#264269")
            el += _windows(week, day, 0.80, 0.0, h, entry.date, "#38bdf8")
            el += _box(week, day, 0.42, h, 3.2, "#1f3759", "#14253d", "#33598c")
        return el

    # High-rise stepped terrace or sky-garden tower
    if entry.count <= 9 and ratio < 0.78:
        h1, h2 = 28.0 + norm * 22.0, 18.0 + norm * 14.0
        el += _box(week, day, 0.82, 0.0, h1, "#162c47", "#0f1e33", "#23446b")
        el += _windows(week, day, 0.82, 0.0, h1, entry.date, "#00e5ff")
        if variant == 1:
            # Calm emerald sky-garden terrace
            el += _box(week, day, 0.84, h1, 3.2, "#0d4f43", "#093830", "#00ffa3")
            el += _box(week, day, 0.60, h1 + 3.2, h2, "#1c3859", "#12263d", "#2c5685")
            el += _windows(week, day, 0.60, h1 + 3.2, h2, f"{entry.date}-t", "#00ffa3")
        else:
            el += _box(week, day, 0.58, h1, h2, "#1d3a5c", "#132840", "#2f5d8f")
            el += _windows(week, day, 0.58, h1, h2, f"{entry.date}-t", "#7dd3fc")
        return el

    # Peak architectural landmark (clean multi-tier Art Deco setback, soft crown glow)
    t1, t2, t3 = 42.0 + norm * 30.0, 22.0 + norm * 16.0, 12.0 + norm * 10.0
    el += _box(week, day, 0.84, 0.0, t1, "#183252", "#102238", "#264e7d")
    el += _windows(week, day, 0.84, 0.0, t1, entry.date, "#00e5ff")
    el += _box(week, day, 0.62, t1, t2, "#1e3f66", "#142c47", "#30639c")
    el += _windows(week, day, 0.62, t1, t2, f"{entry.date}-2", "#00ffa3")
    crown_top = "#00e5ff" if variant % 2 == 0 else "#a78bfa"
    el += _box(week, day, 0.40, t1 + t2, t3, "#254d7a", "#193657", crown_top)
    return el


def build_skyline_svg(weeks: list[list[ContributionDay]], username: str) -> str:
    """Build the chill, profile-harmonized 3D isometric skyline SVG."""
    all_days = [d for w in weeks for d in w]
    total_commits = sum(d.count for d in all_days)
    active_towers = sum(1 for d in all_days if d.count > 0)
    max_count = max((d.count for d in all_days), default=1)
    num_weeks, num_days = max(len(weeks), 1), 7

    global ORIGIN_X, ORIGIN_Y
    ORIGIN_X = (1100.0 - (num_weeks + num_days) * (TILE_W / 2.0)) / 2.0 + num_days * (TILE_W / 2.0)
    ORIGIN_Y = 172.0

    pad, slab_depth = 0.65, 14.0
    i_n, i_e, i_s, i_w = (
        iso_project(-pad, -pad, 0),
        iso_project(num_weeks + pad, -pad, 0),
        iso_project(num_weeks + pad, num_days + pad, 0),
        iso_project(-pad, num_days + pad, 0),
    )
    b_e, b_s, b_w = (
        iso_project(num_weeks + pad, -pad, -slab_depth),
        iso_project(num_weeks + pad, num_days + pad, -slab_depth),
        iso_project(-pad, num_days + pad, -slab_depth),
    )

    w_pad = 1.65
    w_n, w_e, w_s, w_w = (
        iso_project(-w_pad, -w_pad, -slab_depth - 2),
        iso_project(num_weeks + w_pad, -w_pad, -slab_depth - 2),
        iso_project(num_weeks + w_pad, num_days + w_pad, -slab_depth - 2),
        iso_project(-w_pad, num_days + w_pad, -slab_depth - 2),
    )

    streets: list[str] = []
    for w in range(0, num_weeks + 1, 4):
        p1, p2 = iso_project(w, 0, 0.2), iso_project(w, num_days, 0.2)
        streets.append(f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" stroke="#1e3557" stroke-width="0.55" opacity="0.55"/>')
    for d in range(0, num_days + 1):
        p1, p2 = iso_project(0, d, 0.2), iso_project(num_weeks, d, 0.2)
        streets.append(f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" stroke="#1e3557" stroke-width="0.55" opacity="0.45"/>')

    buildings = [
        part
        for w_idx, week in enumerate(weeks)
        for d_idx, entry in enumerate(week)
        for part in _render_building(w_idx, d_idx, entry, max_count)
    ]

    stars = [
        f'<circle cx="{round(_seed(f"sx-{i}") * 1080 + 10, 1)}" cy="{round(_seed(f"sy-{i}") * 180 + 14, 1)}" '
        f'r="{round(0.6 + _seed(f"sr-{i}") * 0.9, 2)}" fill="#c9d1d9" opacity="{round(0.15 + _seed(f"so-{i}") * 0.35, 2)}"/>'
        for i in range(26)
    ]

    safe_user = escape(username)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 540" width="100%" height="540">
  <defs>
    <linearGradient id="bgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#070b14"/>
      <stop offset="55%" stop-color="#0d1324"/>
      <stop offset="100%" stop-color="#0a1220"/>
    </linearGradient>
    <radialGradient id="ambientGlow" cx="50%" cy="55%" r="52%">
      <stop offset="0%" stop-color="#00e5ff" stop-opacity="0.10"/>
      <stop offset="55%" stop-color="#00ffa3" stop-opacity="0.04"/>
      <stop offset="100%" stop-color="#070b14" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="borderGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#00e5ff"/>
      <stop offset="55%" stop-color="#00ffa3"/>
      <stop offset="100%" stop-color="#8b5cf6"/>
    </linearGradient>
    <clipPath id="frameClip">
      <rect x="2" y="2" width="1096" height="536" rx="14"/>
    </clipPath>
  </defs>

  <style>
    .mono {{
      font-family: 'Fira Code', 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .island-float {{
      animation: calmFloat 9s ease-in-out infinite;
    }}
    .water-glow {{
      animation: calmWater 7s ease-in-out infinite alternate;
    }}
    .twinkle {{
      animation: calmTwinkle 5s ease-in-out infinite alternate;
    }}
    .led {{
      animation: calmLed 2.6s ease-in-out infinite;
    }}
    @keyframes calmFloat {{
      0%, 100% {{ transform: translateY(0px); }}
      50% {{ transform: translateY(-4px); }}
    }}
    @keyframes calmWater {{
      0% {{ opacity: 0.28; }}
      100% {{ opacity: 0.52; }}
    }}
    @keyframes calmTwinkle {{
      0% {{ opacity: 0.82; }}
      100% {{ opacity: 0.32; }}
    }}
    @keyframes calmLed {{
      0%, 100% {{ opacity: 1; }}
      50% {{ opacity: 0.3; }}
    }}
  </style>

  <g clip-path="url(#frameClip)">
    <rect x="0" y="0" width="1100" height="540" fill="url(#bgGrad)"/>
    <rect x="0" y="0" width="1100" height="540" fill="url(#ambientGlow)"/>
    <g>{"".join(stars)}</g>

    <g class="island-float">
      <polygon class="water-glow" points="{_pts([w_n, w_e, w_s, w_w])}" fill="#00e5ff" fill-opacity="0.08" stroke="#00e5ff" stroke-width="0.7" stroke-opacity="0.32"/>

      <polygon points="{_pts([i_w, i_s, b_s, b_w])}" fill="#0e1729" stroke="#1e2d4a" stroke-width="0.8"/>
      <polygon points="{_pts([i_s, i_e, b_e, b_s])}" fill="#09101e" stroke="#1e2d4a" stroke-width="0.8"/>
      <polygon points="{_pts([i_n, i_e, i_s, i_w])}" fill="#111b30" stroke="#1f3557" stroke-width="0.9"/>

      <g>{"".join(streets)}</g>
      <g>{"".join(buildings)}</g>
    </g>

    <g transform="translate(24, 22)">
      <rect x="0" y="0" width="430" height="58" rx="8" fill="#0a1120" fill-opacity="0.86" stroke="#1f3557" stroke-width="1"/>
      <circle class="led" cx="18" cy="21" r="3.5" fill="#00ffa3"/>
      <text x="30" y="25" class="mono" font-size="11.5" font-weight="700" fill="#00e5ff" letter-spacing="1.2">CONTRIBUTION SKYLINE // LO-FI NIGHT</text>
      <text x="16" y="45" class="mono" font-size="10.5" fill="#8b949e">@{safe_user}  ·  <tspan fill="#00ffa3">{total_commits}</tspan> commits  ·  <tspan fill="#c9d1d9">{active_towers}</tspan> towers  ·  peak <tspan fill="#f5d08a">{max_count}</tspan>/day</text>
    </g>
  </g>

  <rect x="2" y="2" width="1096" height="536" rx="14" fill="none" stroke="url(#borderGrad)" stroke-width="1.3" opacity="0.55"/>
</svg>
"""


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for generating the chill 3D contribution skyline SVG."""
    parser = argparse.ArgumentParser(description="Generate chill 3D contribution skyline SVG.")
    parser.add_argument("--username", required=True, help="GitHub username")
    parser.add_argument("--output", default="assets/manhattan-skyline.svg", help="Output SVG path")
    args = parser.parse_args(argv)

    weeks = fetch_contributions(args.username, token=os.getenv("GITHUB_TOKEN"))
    svg = build_skyline_svg(weeks, username=args.username)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        handle.write(svg)
    print(f"Generated chill skyline at {args.output} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
