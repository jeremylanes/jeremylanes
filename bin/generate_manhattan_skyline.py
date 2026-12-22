"""Generate a 3D isometric Manhattan skyline SVG from GitHub contributions.

This module fetches a user's GitHub contribution calendar (via the GitHub
GraphQL API when ``GITHUB_TOKEN`` is available, or the public contributions
HTML endpoint as a fallback) and renders each active day as a miniature
illuminated Manhattan skyscraper on an isometric island.

Usage example::

    python3 bin/generate_manhattan_skyline.py --username jeremylanes \\
        --output assets/manhattan-skyline.svg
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
    """Single day entry from a GitHub contribution calendar.

    :param date: ISO date string (``YYYY-MM-DD``).
    :param count: Number of contributions recorded on that day.
    :param weekday: Day of week index from 0 (Sunday) to 6 (Saturday).

    Usage example::

        day = ContributionDay(date="2026-05-01", count=7, weekday=5)
    """

    date: str
    count: int
    weekday: int


def iso_project(
    week: float,
    day: float,
    elevation: float = 0.0,
    origin_x: float | None = None,
    origin_y: float | None = None,
) -> tuple[float, float]:
    """Project 3D grid coordinates onto 2D isometric canvas coordinates.

    :param week: Week column coordinate along the island's long axis.
    :param day: Weekday row coordinate along the island's short axis.
    :param elevation: Vertical height above ground level in pixels.
    :param origin_x: Optional horizontal anchor of grid origin ``(0, 0, 0)``.
    :param origin_y: Optional vertical anchor of grid origin ``(0, 0, 0)``.
    :returns: Tuple ``(x, y)`` in SVG viewport coordinates.

    Usage example::

        x, y = iso_project(10, 3, elevation=45.0)
    """
    ox = ORIGIN_X if origin_x is None else origin_x
    oy = ORIGIN_Y if origin_y is None else origin_y
    x = ox + (week - day) * (TILE_W / 2.0)
    y = oy + (week + day) * (TILE_H / 2.0) - elevation
    return round(x, 2), round(y, 2)


def classify_building_tier(count: int, max_count: int) -> str:
    """Map a daily contribution count to a Manhattan architectural tier.

    :param count: Contributions recorded on a given day.
    :param max_count: Maximum daily contributions observed across the year.
    :returns: One of ``"park"``, ``"brownstone"``, ``"midrise"``,
        ``"highrise"``, or ``"supertall"``.

    Usage example::

        tier = classify_building_tier(12, 15)
    """
    if count <= 0:
        return "park"
    peak = max(max_count, 1)
    ratio = count / peak
    if count >= 10 or ratio >= 0.78:
        return "supertall"
    if count >= 6 or ratio >= 0.48:
        return "highrise"
    if count >= 3 or ratio >= 0.22:
        return "midrise"
    return "brownstone"


def parse_contributions_html(html: str) -> list[ContributionDay]:
    """Extract contribution days from GitHub's public contributions HTML.

    :param html: Raw HTML returned by ``https://github.com/users/<user>/contributions``.
    :returns: Chronologically sorted list of :class:`ContributionDay`.

    Usage example::

        days = parse_contributions_html(html_text)
    """
    tooltips: dict[str, int] = {}
    for match in re.finditer(
        r'<tool-tip[^>]*for="([^"]+)"[^>]*>([^<]+)</tool-tip>',
        html,
    ):
        comp_id, text = match.group(1), match.group(2).strip()
        num_match = re.search(r"(\d+)\s+contribution", text)
        tooltips[comp_id] = int(num_match.group(1)) if num_match else 0

    days: list[ContributionDay] = []
    for td_match in re.finditer(r"<td\b([^>]+)>", html):
        attrs = td_match.group(1)
        date_m = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', attrs)
        if not date_m:
            continue
        id_m = re.search(r'id="([^"]+)"', attrs)
        level_m = re.search(r'data-level="(\d+)"', attrs)
        comp_id = id_m.group(1) if id_m else ""
        if comp_id in tooltips:
            count = tooltips[comp_id]
        else:
            level = int(level_m.group(1)) if level_m else 0
            count = (0, 2, 5, 9, 14)[min(level, 4)]
        weekday = int(comp_id.split("-")[-2]) if comp_id.count("-") >= 2 else 0
        days.append(ContributionDay(date=date_m.group(1), count=count, weekday=weekday))

    days.sort(key=lambda item: item.date)
    return days


def group_days_into_weeks(days: list[ContributionDay]) -> list[list[ContributionDay]]:
    """Group a flat chronological list of contribution days into 7-day weeks.

    :param days: Sorted list of :class:`ContributionDay`.
    :returns: List of week lists, each containing up to 7 days.

    Usage example::

        weeks = group_days_into_weeks(days)
    """
    weeks: list[list[ContributionDay]] = []
    current: list[ContributionDay] = []
    for index, day in enumerate(days):
        current.append(ContributionDay(day.date, day.count, index % 7))
        if len(current) == 7:
            weeks.append(current)
            current = []
    if current:
        weeks.append(current)
    return weeks


def fetch_contributions(username: str, token: str | None = None) -> list[list[ContributionDay]]:
    """Fetch a GitHub user's contribution calendar as weekly rows.

    Uses the GitHub GraphQL API when ``token`` is provided, otherwise falls
    back to the public contributions HTML endpoint.

    :param username: GitHub login handle.
    :param token: Optional GitHub personal access or Actions token.
    :returns: Nested list of :class:`ContributionDay` grouped by week.
    :raises RuntimeError: If the contribution data cannot be fetched.

    Usage example::

        weeks = fetch_contributions("jeremylanes", os.getenv("GITHUB_TOKEN"))
    """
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
                "User-Agent": "manhattan-skyline-generator",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw_weeks = (
            data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
        )
        return [
            [
                ContributionDay(
                    date=d["date"],
                    count=int(d["contributionCount"]),
                    weekday=int(d["weekday"]),
                )
                for d in week["contributionDays"]
            ]
            for week in raw_weeks
        ]

    url = f"https://github.com/users/{username}/contributions"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        html = resp.read().decode("utf-8", errors="ignore")
    days = parse_contributions_html(html)
    if not days:
        raise RuntimeError(f"No contribution days parsed for user '{username}'.")
    return group_days_into_weeks(days)


def _seed_float(key: str) -> float:
    """Return a deterministic pseudo-random float in ``[0.0, 1.0)`` for ``key``.

    :param key: Arbitrary string seed.
    :returns: Deterministic float between 0 and 1.

    Usage example::

        val = _seed_float("2026-01-01-win-2")
    """
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, "big") / 0xFFFFFFFF


def _pts(coords: list[tuple[float, float]]) -> str:
    """Format a list of 2D points for an SVG polygon ``points`` attribute.

    :param coords: Sequence of ``(x, y)`` tuples.
    :returns: Space-delimited ``"x,y"`` string.

    Usage example::

        attr = _pts([(0, 0), (10, 5), (0, 10)])
    """
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)


def _render_box(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    left_fill: str,
    right_fill: str,
    top_fill: str,
    stroke: str = "#0a1222",
) -> list[str]:
    """Render an isometric 3D rectangular prism as three SVG polygons.

    :param week: Grid week coordinate of the lot center.
    :param day: Grid weekday coordinate of the lot center.
    :param size: Footprint fraction within the ``1x1`` lot (e.g. ``0.82``).
    :param base_z: Starting elevation in pixels.
    :param height: Vertical extrusion height in pixels.
    :param left_fill: Fill color for the south-west facade.
    :param right_fill: Fill color for the south-east facade.
    :param top_fill: Fill color for the rooftop face.
    :param stroke: Subtle edge stroke color.
    :returns: List of SVG ``<polygon>`` element strings.

    Usage example::

        polys = _render_box(4, 2, 0.8, 0.0, 36.0, "#182b49", "#101e36", "#27416b")
    """
    margin = (1.0 - size) / 2.0
    w0, w1 = week + margin, week + 1.0 - margin
    d0, d1 = day + margin, day + 1.0 - margin
    top_z = base_z + height

    p_n = iso_project(w0, d0, top_z)
    p_e = iso_project(w1, d0, top_z)
    p_s = iso_project(w1, d1, top_z)
    p_w = iso_project(w0, d1, top_z)

    b_e = iso_project(w1, d0, base_z)
    b_s = iso_project(w1, d1, base_z)
    b_w = iso_project(w0, d1, base_z)

    return [
        f'<polygon points="{_pts([p_w, p_s, b_s, b_w])}" fill="{left_fill}" stroke="{stroke}" stroke-width="0.45"/>',
        f'<polygon points="{_pts([p_s, p_e, b_e, b_s])}" fill="{right_fill}" stroke="{stroke}" stroke-width="0.45"/>',
        f'<polygon points="{_pts([p_n, p_e, p_s, p_w])}" fill="{top_fill}" stroke="{stroke}" stroke-width="0.45"/>',
    ]


def _render_windows(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    seed_key: str,
    accent: str,
) -> list[str]:
    """Render illuminated miniature office windows on both visible facades.

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Building footprint fraction.
    :param base_z: Base elevation of this building section.
    :param height: Height of this building section.
    :param seed_key: Deterministic seed string (typically the ISO date).
    :param accent: Highlight window color for the building's architectural style.
    :returns: List of SVG ``<polygon>`` strings representing lit windows.

    Usage example::

        wins = _render_windows(5, 3, 0.82, 0.0, 48.0, "2026-04-12", "#00e5ff")
    """
    floors = max(1, int((height - 5.0) // 6.5))
    margin = (1.0 - size) / 2.0
    w0, w1 = week + margin, week + 1.0 - margin
    d0, d1 = day + margin, day + 1.0 - margin
    cols = 2 if size >= 0.6 else 1
    elements: list[str] = []

    for floor in range(floors):
        z0 = base_z + 3.5 + floor * 6.2
        z1 = z0 + 2.6
        if z1 >= base_z + height - 2.0:
            break

        for col in range(cols):
            t0 = (col + 0.22) / cols
            t1 = (col + 0.78) / cols

            # Left facade (along week axis at d = d1)
            if _seed_float(f"{seed_key}-L-{floor}-{col}") > 0.26:
                lit = accent if _seed_float(f"{seed_key}-Lc-{floor}-{col}") > 0.42 else "#ffd166"
                lw0 = w0 + (w1 - w0) * t0
                lw1 = w0 + (w1 - w0) * t1
                pts = [
                    iso_project(lw0, d1, z1),
                    iso_project(lw1, d1, z1),
                    iso_project(lw1, d1, z0),
                    iso_project(lw0, d1, z0),
                ]
                cls = ' class="twinkle"' if _seed_float(f"{seed_key}-Lt-{floor}-{col}") > 0.86 else ""
                elements.append(f'<polygon points="{_pts(pts)}" fill="{lit}" opacity="0.88"{cls}/>')

            # Right facade (along day axis at w = w1)
            if _seed_float(f"{seed_key}-R-{floor}-{col}") > 0.30:
                lit = accent if _seed_float(f"{seed_key}-Rc-{floor}-{col}") > 0.45 else "#ffe08a"
                rd0 = d0 + (d1 - d0) * t0
                rd1 = d0 + (d1 - d0) * t1
                pts = [
                    iso_project(w1, rd0, z1),
                    iso_project(w1, rd1, z1),
                    iso_project(w1, rd1, z0),
                    iso_project(w1, rd0, z0),
                ]
                elements.append(f'<polygon points="{_pts(pts)}" fill="{lit}" opacity="0.72"/>')

    return elements


ARCHETYPES_BY_TIER: dict[str, tuple[str, ...]] = {
    "brownstone": ("nyc_brownstone", "miami_deco", "paris_haussmann"),
    "midrise": ("chicago_bronze", "miami_condo", "tokyo_neon"),
    "highrise": ("london_shard", "nyc_chrysler", "singapore_garden", "nyc_slanted"),
    "supertall": ("empire_state", "burj_khalifa", "willis_tower", "petronas_crown"),
}


def select_building_archetype(tier: str, seed_key: str) -> str:
    """Deterministically select a real-world architectural archetype for a tier.

    :param tier: Building height tier from :func:`classify_building_tier`.
    :param seed_key: Deterministic seed string (typically the ISO date).
    :returns: Archetype identifier (e.g. ``"miami_deco"``, ``"burj_khalifa"``).

    Usage example::

        style = select_building_archetype("supertall", "2026-07-04")
    """
    options = ARCHETYPES_BY_TIER.get(tier, ("park",))
    idx = int(_seed_float(f"arch-{seed_key}") * len(options)) % len(options)
    return options[idx]


def _render_pyramid(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    left_fill: str,
    right_fill: str,
    stroke: str = "#0a1222",
) -> list[str]:
    """Render an isometric 3D pyramid or tapered glass obelisk.

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Base footprint fraction within the ``1x1`` lot.
    :param base_z: Starting elevation in pixels.
    :param height: Vertical height to the apex in pixels.
    :param left_fill: Fill color for the south-west triangular face.
    :param right_fill: Fill color for the south-east triangular face.
    :param stroke: Edge stroke color.
    :returns: List of SVG ``<polygon>`` strings.

    Usage example::

        polys = _render_pyramid(8, 2, 0.72, 40.0, 28.0, "#cbd5e1", "#94a3b8")
    """
    margin = (1.0 - size) / 2.0
    w0, w1 = week + margin, week + 1.0 - margin
    d0, d1 = day + margin, day + 1.0 - margin

    apex = iso_project(week + 0.5, day + 0.5, base_z + height)
    b_e = iso_project(w1, d0, base_z)
    b_s = iso_project(w1, d1, base_z)
    b_w = iso_project(w0, d1, base_z)

    return [
        f'<polygon points="{_pts([b_w, b_s, apex])}" fill="{left_fill}" stroke="{stroke}" stroke-width="0.45"/>',
        f'<polygon points="{_pts([b_s, b_e, apex])}" fill="{right_fill}" stroke="{stroke}" stroke-width="0.45"/>',
    ]


def _render_slanted_box(
    week: float,
    day: float,
    size: float,
    base_z: float,
    low_h: float,
    high_h: float,
    left_fill: str,
    right_fill: str,
    roof_fill: str,
    stroke: str = "#0a1222",
) -> list[str]:
    """Render an isometric tower with a diagonal slanted modern roof.

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Footprint fraction within the ``1x1`` lot.
    :param base_z: Base elevation in pixels.
    :param low_h: Lower roof edge height above ``base_z``.
    :param high_h: Higher roof edge height above ``base_z``.
    :param left_fill: Fill color for the south-west facade.
    :param right_fill: Fill color for the south-east facade.
    :param roof_fill: Fill color for the diagonal glass roof slope.
    :param stroke: Edge stroke color.
    :returns: List of SVG ``<polygon>`` strings.

    Usage example::

        polys = _render_slanted_box(3, 5, 0.8, 0.0, 52.0, 72.0, "#223c63", "#152947", "#38bdf8")
    """
    margin = (1.0 - size) / 2.0
    w0, w1 = week + margin, week + 1.0 - margin
    d0, d1 = day + margin, day + 1.0 - margin

    p_n = iso_project(w0, d0, base_z + high_h)
    p_e = iso_project(w1, d0, base_z + high_h)
    p_s = iso_project(w1, d1, base_z + low_h)
    p_w = iso_project(w0, d1, base_z + low_h)

    b_e = iso_project(w1, d0, base_z)
    b_s = iso_project(w1, d1, base_z)
    b_w = iso_project(w0, d1, base_z)

    return [
        f'<polygon points="{_pts([p_w, p_s, b_s, b_w])}" fill="{left_fill}" stroke="{stroke}" stroke-width="0.45"/>',
        f'<polygon points="{_pts([p_s, p_e, b_e, b_s])}" fill="{right_fill}" stroke="{stroke}" stroke-width="0.45"/>',
        f'<polygon points="{_pts([p_n, p_e, p_s, p_w])}" fill="{roof_fill}" stroke="{stroke}" stroke-width="0.5"/>',
    ]


def _render_building(week: int, day: int, entry: ContributionDay, max_count: int) -> list[str]:
    """Render a single world-skyline city lot inspired by global iconic towers.

    :param week: Week index along the island length.
    :param day: Weekday index across the island width.
    :param entry: Contribution data for this lot.
    :param max_count: Maximum daily contributions across the calendar.
    :returns: List of SVG markup strings for this lot.

    Usage example::

        svg_parts = _render_building(12, 4, ContributionDay("2026-03-10", 9, 4), 14)
    """
    tier = classify_building_tier(entry.count, max_count)
    if tier == "park":
        roll = _seed_float(f"{entry.date}-park")
        if roll > 0.78:
            # Miniature Miami / Venice illuminated water canal plaza
            return _render_box(week, day, 0.86, 0.0, 1.2, "#092b3d", "#061d2b", "#0d3d56", stroke="#091524")
        lot = _render_box(week, day, 0.86, 0.0, 1.8, "#0c2b26", "#081f1c", "#103b32", stroke="#091524")
        if roll > 0.35:
            tx, ty = iso_project(week + 0.5, day + 0.5, 3.4)
            lot.append(f'<circle cx="{tx}" cy="{ty}" r="2.0" fill="#10b981" opacity="0.7"/>')
        return lot

    peak = max(max_count, 1)
    norm = math.sqrt(entry.count / peak)
    arch = select_building_archetype(tier, entry.date)
    el: list[str] = []

    # --- LOW-RISE ARCHETYPES (NYC Brownstone, Miami Art Deco, Paris Haussmann) ---
    if arch == "nyc_brownstone":
        h = 13.0 + norm * 16.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#6b3a2e", "#47251d", "#854b3c"))
        el.extend(_render_windows(week, day, 0.82, 0.0, h, entry.date, "#ffd166"))
        # Classic NYC rooftop water tower
        el.extend(_render_box(week, day, 0.28, h, 4.5, "#5c4033", "#3d2a22", "#755242"))
        return el

    if arch == "miami_deco":
        h = 14.0 + norm * 18.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#2d5966", "#1d3d47", "#3f7a8a"))
        el.extend(_render_windows(week, day, 0.82, 0.0, h, entry.date, "#00f5d4"))
        # Glowing Miami Beach neon pink rooftop crown strip
        el.extend(_render_box(week, day, 0.84, h, 2.2, "#ff4d94", "#c92a6a", "#ff85b3"))
        return el

    if arch == "paris_haussmann":
        h = 12.0 + norm * 15.0
        el.extend(_render_box(week, day, 0.84, 0.0, h, "#5b6475", "#3f4654", "#707a8f"))
        el.extend(_render_windows(week, day, 0.84, 0.0, h, entry.date, "#ffe08a"))
        # Parisian zinc mansard sloped roof
        el.extend(_render_pyramid(week, day, 0.84, h, 7.5, "#2b384d", "#1d2738"))
        return el

    # --- MID-RISE ARCHETYPES (Chicago Bronze, Miami Condo, Tokyo Shibuya Neon) ---
    if arch == "chicago_bronze":
        h = 26.0 + norm * 30.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#4d3e2e", "#33291e", "#66533e"))
        el.extend(_render_windows(week, day, 0.82, 0.0, h, entry.date, "#fbbf24"))
        el.extend(_render_box(week, day, 0.50, h, 5.5, "#5c4a38", "#3d3124", "#78624b"))
        return el

    if arch == "miami_condo":
        h = 28.0 + norm * 32.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#145e78", "#0d4054", "#2282a3"))
        # Bright horizontal oceanfront balcony slabs
        for z in range(6, int(h) - 2, 8):
            el.extend(_render_box(week, day, 0.86, float(z), 1.4, "#7dd3fc", "#38bdf8", "#bae6fd", stroke="none"))
        el.extend(_render_box(week, day, 0.45, h, 4.0, "#00f5d4", "#00b89e", "#67fff0"))
        return el

    if arch == "tokyo_neon":
        h = 26.0 + norm * 34.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#181d36", "#101326", "#262f54"))
        el.extend(_render_windows(week, day, 0.82, 0.0, h, entry.date, "#00e5ff"))
        # Vertical Shibuya neon signage strip on facade
        s0 = iso_project(week + 0.16, day + 0.91, 4.0)
        s1 = iso_project(week + 0.16, day + 0.91, h - 3.0)
        el.append(
            f'<line x1="{s0[0]}" y1="{s0[1]}" x2="{s1[0]}" y2="{s1[1]}" '
            f'stroke="#ff2e88" stroke-width="2.0" stroke-linecap="round" opacity="0.9"/>'
        )
        el.extend(_render_box(week, day, 0.48, h, 5.0, "#ff2e88", "#b81d60", "#ff66a8"))
        return el

    # --- HIGH-RISE ARCHETYPES (London Shard, NYC Chrysler, Singapore Sky-Garden, NYC Slanted) ---
    if arch == "london_shard":
        base_h = 18.0 + norm * 16.0
        spire_h = 48.0 + norm * 38.0
        el.extend(_render_box(week, day, 0.80, 0.0, base_h, "#1a486b", "#11324d", "#266491"))
        el.extend(_render_pyramid(week, day, 0.80, base_h, spire_h, "#2974a6", "#184b70", stroke="#7dd3fc"))
        tip_x, tip_y = iso_project(week + 0.5, day + 0.5, base_h + spire_h)
        el.append(f'<circle class="beacon" cx="{tip_x}" cy="{tip_y}" r="2.0" fill="#00e5ff"/>')
        return el

    if arch == "nyc_chrysler":
        h1 = 36.0 + norm * 32.0
        el.extend(_render_box(week, day, 0.82, 0.0, h1, "#32455e", "#202e42", "#476080"))
        el.extend(_render_windows(week, day, 0.82, 0.0, h1, entry.date, "#fde68a"))
        # Iconic silver Art Deco sunburst terraced crown + needle spire
        el.extend(_render_box(week, day, 0.62, h1, 10.0, "#94a3b8", "#64748b", "#cbd5e1"))
        el.extend(_render_pyramid(week, day, 0.58, h1 + 10.0, 22.0, "#cbd5e1", "#94a3b8", stroke="#f8fafc"))
        b_x, b_y = iso_project(week + 0.5, day + 0.5, h1 + 32.0)
        t_x, t_y = iso_project(week + 0.5, day + 0.5, h1 + 44.0)
        el.append(f'<line x1="{b_x}" y1="{b_y}" x2="{t_x}" y2="{t_y}" stroke="#f8fafc" stroke-width="1.2"/>')
        return el

    if arch == "singapore_garden":
        h1 = 24.0 + norm * 22.0
        h2 = 22.0 + norm * 20.0
        el.extend(_render_box(week, day, 0.84, 0.0, h1, "#163d4f", "#0e2936", "#1e536b"))
        el.extend(_render_windows(week, day, 0.84, 0.0, h1, entry.date, "#7dd3fc"))
        # Glowing mid-tower emerald Sky-Garden terrace
        el.extend(_render_box(week, day, 0.88, h1, 4.5, "#059669", "#047857", "#10b981"))
        el.extend(_render_box(week, day, 0.66, h1 + 4.5, h2, "#1c4d63", "#123445", "#00ffa3"))
        el.extend(_render_windows(week, day, 0.66, h1 + 4.5, h2, f"{entry.date}-sg", "#00ffa3"))
        return el

    if arch == "nyc_slanted":
        low_h = 44.0 + norm * 32.0
        high_h = low_h + 18.0
        el.extend(_render_slanted_box(week, day, 0.82, 0.0, low_h, high_h, "#233d63", "#152845", "#38bdf8"))
        el.extend(_render_windows(week, day, 0.82, 0.0, low_h - 2.0, entry.date, "#00e5ff"))
        return el

    # --- SUPERTALL WORLD ICONS (Empire State, Burj Khalifa, Willis Tower, Petronas/Shanghai) ---
    if arch == "burj_khalifa":
        t1 = 36.0 + norm * 28.0
        t2 = 26.0 + norm * 20.0
        t3 = 20.0 + norm * 16.0
        t4 = 16.0 + norm * 12.0
        el.extend(_render_box(week, day, 0.88, 0.0, t1, "#2a5678", "#1b3b54", "#3c75a1"))
        el.extend(_render_windows(week, day, 0.88, 0.0, t1, entry.date, "#bae6fd"))
        el.extend(_render_box(week, day, 0.66, t1, t2, "#356a94", "#224a69", "#4f8ec2"))
        el.extend(_render_windows(week, day, 0.66, t1, t2, f"{entry.date}-b2", "#00e5ff"))
        el.extend(_render_box(week, day, 0.44, t1 + t2, t3, "#4885b5", "#2f5f85", "#7dd3fc"))
        el.extend(_render_pyramid(week, day, 0.34, t1 + t2 + t3, t4 + 14.0, "#bae6fd", "#7dd3fc", stroke="#e0f2fe"))
        total_h = t1 + t2 + t3 + t4 + 14.0
        bx, by = iso_project(week + 0.5, day + 0.5, total_h)
        tx, ty = iso_project(week + 0.5, day + 0.5, total_h + 18.0)
        el.append(f'<line x1="{bx}" y1="{by}" x2="{tx}" y2="{ty}" stroke="#e0f2fe" stroke-width="1.3"/>')
        el.append(f'<circle class="beacon" cx="{tx}" cy="{ty}" r="2.7" fill="#00e5ff" filter="url(#beaconGlow)"/>')
        return el

    if arch == "willis_tower":
        # Chicago Willis (Sears) Tower: obsidian bundled tubes + twin white antennas
        t1 = 48.0 + norm * 38.0
        t2 = 26.0 + norm * 22.0
        el.extend(_render_box(week, day, 0.88, 0.0, t1, "#1e222e", "#12151f", "#2f3547"))
        el.extend(_render_windows(week, day, 0.88, 0.0, t1, entry.date, "#ffd166"))
        el.extend(_render_box(week, day, 0.58, t1, t2, "#252a38", "#171b26", "#394157"))
        el.extend(_render_windows(week, day, 0.58, t1, t2, f"{entry.date}-w2", "#fde68a"))
        top_z = t1 + t2
        for ox, oy in ((0.35, 0.38), (0.65, 0.62)):
            bx, by = iso_project(week + ox, day + oy, top_z)
            tx, ty = iso_project(week + ox, day + oy, top_z + 24.0)
            el.append(f'<line x1="{bx}" y1="{by}" x2="{tx}" y2="{ty}" stroke="#f8fafc" stroke-width="1.3"/>')
            el.append(f'<circle class="beacon" cx="{tx}" cy="{ty}" r="2.3" fill="#ff3b6b" filter="url(#beaconGlow)"/>')
        return el

    if arch == "petronas_crown":
        t1 = 44.0 + norm * 36.0
        t2 = 24.0 + norm * 20.0
        el.extend(_render_box(week, day, 0.84, 0.0, t1, "#194552", "#102e38", "#236070"))
        el.extend(_render_windows(week, day, 0.84, 0.0, t1, entry.date, "#00ffa3"))
        el.extend(_render_box(week, day, 0.60, t1, t2, "#225c6b", "#16404d", "#fbbf24"))
        el.extend(_render_windows(week, day, 0.60, t1, t2, f"{entry.date}-p2", "#fbbf24"))
        el.extend(_render_pyramid(week, day, 0.46, t1 + t2, 18.0, "#fbbf24", "#d97706", stroke="#fef08a"))
        bx, by = iso_project(week + 0.5, day + 0.5, t1 + t2 + 18.0)
        tx, ty = iso_project(week + 0.5, day + 0.5, t1 + t2 + 34.0)
        el.append(f'<line x1="{bx}" y1="{by}" x2="{tx}" y2="{ty}" stroke="#fef08a" stroke-width="1.3"/>')
        el.append(f'<circle class="beacon" cx="{tx}" cy="{ty}" r="2.6" fill="#ff3b6b" filter="url(#beaconGlow)"/>')
        return el

    # Default supertall: NYC Empire State Art Deco classic
    t1 = 46.0 + norm * 38.0
    t2 = 22.0 + norm * 18.0
    t3 = 12.0 + norm * 10.0
    total_h = t1 + t2 + t3
    el.extend(_render_box(week, day, 0.86, 0.0, t1, "#3b475e", "#273042", "#526280"))
    el.extend(_render_windows(week, day, 0.86, 0.0, t1, entry.date, "#ffd166"))
    el.extend(_render_box(week, day, 0.60, t1, t2, "#4a5975", "#323d52", "#677b9e"))
    el.extend(_render_windows(week, day, 0.60, t1, t2, f"{entry.date}-e2", "#00e5ff"))
    el.extend(_render_box(week, day, 0.36, t1 + t2, t3, "#64748b", "#475569", "#00e5ff"))
    bx, by = iso_project(week + 0.5, day + 0.5, total_h)
    tx, ty = iso_project(week + 0.5, day + 0.5, total_h + 24.0)
    el.append(f'<line x1="{bx}" y1="{by}" x2="{tx}" y2="{ty}" stroke="#e2e8f0" stroke-width="1.4"/>')
    el.append(f'<circle class="beacon" cx="{tx}" cy="{ty}" r="2.7" fill="#ff3b6b" filter="url(#beaconGlow)"/>')
    return el


def _render_block(week: int, day: int, entry: ContributionDay, max_count: int) -> list[str]:
    """Render a single classic 3D isometric neon-green contribution block.

    :param week: Week index along the grid length.
    :param day: Weekday index across the grid width.
    :param entry: Contribution data for this cell.
    :param max_count: Maximum daily contributions across the calendar.
    :returns: List of SVG markup strings for this block.

    Usage example::

        svg_parts = _render_block(12, 4, ContributionDay("2026-03-10", 9, 4), 14)
    """
    if entry.count <= 0:
        return _render_box(week, day, 0.84, 0.0, 2.2, "#132030", "#0c1521", "#18293d", stroke="#09111c")

    peak = max(max_count, 1)
    ratio = entry.count / peak
    height = 10.0 + math.sqrt(ratio) * 98.0

    if ratio >= 0.72:
        left, right, top = "#00c885", "#008f5f", "#00ffa3"
    elif ratio >= 0.42:
        left, right, top = "#00a86b", "#00754b", "#10d98e"
    elif ratio >= 0.18:
        left, right, top = "#0d7d52", "#085739", "#14b374"
    else:
        left, right, top = "#0c573c", "#073d2a", "#117a54"

    return _render_box(week, day, 0.84, 0.0, height, left, right, top, stroke="#061214")


def build_skyline_svg(
    weeks: list[list[ContributionDay]],
    username: str,
    style: str = "manhattan",
) -> str:
    """Build the complete animated 3D contribution SVG document.

    :param weeks: Weekly contribution rows (typically 52 or 53 weeks).
    :param username: GitHub username displayed in the skyline HUD.
    :param style: Visual style, either ``"manhattan"`` (illuminated skyscrapers)
        or ``"blocks"`` (classic 3D isometric green contribution blocks).
    :returns: Complete UTF-8 SVG document string.

    Usage example::

        svg_xml = build_skyline_svg(weeks, username="jeremylanes", style="manhattan")
    """
    all_days = [day for week in weeks for day in week]
    total_commits = sum(day.count for day in all_days)
    active_towers = sum(1 for day in all_days if day.count > 0)
    max_count = max((day.count for day in all_days), default=1)
    num_weeks = max(len(weeks), 1)
    num_days = 7

    # Center the island horizontally inside the 1100x540 viewport
    island_span_w = (num_weeks + num_days) * (TILE_W / 2.0)
    origin_x = (1100.0 - island_span_w) / 2.0 + num_days * (TILE_W / 2.0)
    origin_y = 172.0

    global ORIGIN_X, ORIGIN_Y
    ORIGIN_X, ORIGIN_Y = origin_x, origin_y

    # Island foundation slab
    pad = 0.65
    i_n = iso_project(-pad, -pad, 0)
    i_e = iso_project(num_weeks + pad, -pad, 0)
    i_s = iso_project(num_weeks + pad, num_days + pad, 0)
    i_w = iso_project(-pad, num_days + pad, 0)
    slab_depth = 14.0
    b_e = iso_project(num_weeks + pad, -pad, -slab_depth)
    b_s = iso_project(num_weeks + pad, num_days + pad, -slab_depth)
    b_w = iso_project(-pad, num_days + pad, -slab_depth)

    # Water reflection halo beneath Manhattan Island
    w_pad = 1.6
    w_n = iso_project(-w_pad, -w_pad, -slab_depth - 2)
    w_e = iso_project(num_weeks + w_pad, -w_pad, -slab_depth - 2)
    w_s = iso_project(num_weeks + w_pad, num_days + w_pad, -slab_depth - 2)
    w_w = iso_project(-w_pad, num_days + w_pad, -slab_depth - 2)

    # Subtle Manhattan avenue grid lines
    streets: list[str] = []
    for w in range(0, num_weeks + 1, 4):
        p1 = iso_project(w, 0, 0.2)
        p2 = iso_project(w, num_days, 0.2)
        streets.append(
            f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" '
            f'stroke="#00e5ff" stroke-width="0.45" opacity="0.22"/>'
        )
    for d in range(0, num_days + 1):
        p1 = iso_project(0, d, 0.2)
        p2 = iso_project(num_weeks, d, 0.2)
        streets.append(
            f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" '
            f'stroke="#00ffa3" stroke-width="0.45" opacity="0.18"/>'
        )

    # Painter's algorithm: back-to-front by (week + day)
    render_fn = _render_block if style == "blocks" else _render_building
    building_elements: list[str] = []
    for w_idx, week in enumerate(weeks):
        for d_idx, entry in enumerate(week):
            building_elements.extend(render_fn(w_idx, d_idx, entry, max_count))

    # Subtle night-sky stars
    stars = []
    for i in range(36):
        sx = round(_seed_float(f"star-x-{i}") * 1080 + 10, 1)
        sy = round(_seed_float(f"star-y-{i}") * 210 + 12, 1)
        sr = round(0.7 + _seed_float(f"star-r-{i}") * 1.1, 2)
        op = round(0.25 + _seed_float(f"star-o-{i}") * 0.55, 2)
        stars.append(f'<circle cx="{sx}" cy="{sy}" r="{sr}" fill="#e2e8f0" opacity="{op}"/>')

    # Animated Manhattan atmosphere (searchlights + sky cruiser + avenue traffic)
    atmosphere_svg = ""
    if style == "manhattan":
        ave_start = iso_project(0, 3.5, 1.0)
        ave_end = iso_project(num_weeks, 3.5, 1.0)
        atmosphere_svg = f"""
    <!-- Sweeping Skyline Searchlights -->
    <g opacity="0.55">
      <polygon class="searchlight searchlight-l" points="420,255 345,12 405,12" fill="url(#beamCyan)"/>
      <polygon class="searchlight searchlight-r" points="720,310 665,18 725,18" fill="url(#beamEmerald)"/>
    </g>

    <!-- Animated Avenue Light Trail -->
    <line class="traffic-pulse" x1="{ave_start[0]}" y1="{ave_start[1]}" x2="{ave_end[0]}" y2="{ave_end[1]}"
          stroke="#ffd166" stroke-width="1.8" stroke-dasharray="14 68" stroke-linecap="round" opacity="0.75"/>

    <!-- Cruising Sky Helicopter / Drone -->
    <g class="sky-cruiser">
      <line x1="-10" y1="0" x2="10" y2="0" stroke="#00e5ff" stroke-width="1.4" opacity="0.8"/>
      <ellipse cx="0" cy="2" rx="6" ry="2.5" fill="#1e3a5f" stroke="#00e5ff" stroke-width="0.9"/>
      <circle class="beacon" cx="6" cy="2" r="2.2" fill="#ff3b6b" filter="url(#beaconGlow)"/>
      <circle cx="-6" cy="2" r="1.5" fill="#00ffa3"/>
    </g>"""

    hud_title = (
        "3D CONTRIBUTION BLOCKS"
        if style == "blocks"
        else "WORLD CONTRIBUTION SKYLINE // NYC · MIAMI · TOKYO · DUBAI"
    )
    unit_label = "BLOCKS" if style == "blocks" else "TOWERS"
    legend_svg = (
        """    <g transform="translate(808, 492)">
      <rect x="0" y="0" width="268" height="28" rx="6" fill="#070d1a" fill-opacity="0.82" stroke="#1f3557" stroke-width="1"/>
      <text x="14" y="18" class="mono" font-size="9.5" fill="#8b949e">LESS</text>
      <rect x="52" y="9" width="12" height="10" rx="2" fill="#18293d"/>
      <rect x="70" y="9" width="12" height="10" rx="2" fill="#117a54"/>
      <rect x="88" y="9" width="12" height="10" rx="2" fill="#14b374"/>
      <rect x="106" y="9" width="12" height="10" rx="2" fill="#10d98e"/>
      <rect x="124" y="9" width="12" height="10" rx="2" fill="#00ffa3"/>
      <text x="146" y="18" class="mono" font-size="9.5" fill="#8b949e">MORE COMMITS</text>
    </g>"""
        if style == "blocks"
        else """    <g transform="translate(674, 492)">
      <rect x="0" y="0" width="402" height="28" rx="6" fill="#070d1a" fill-opacity="0.82" stroke="#1f3557" stroke-width="1"/>
      <rect x="12" y="9" width="10" height="10" rx="2" fill="#6b3a2e"/>
      <text x="27" y="18" class="mono" font-size="9.5" fill="#8b949e">NYC</text>
      <rect x="60" y="9" width="10" height="10" rx="2" fill="#ff4d94"/>
      <text x="75" y="18" class="mono" font-size="9.5" fill="#8b949e">MIAMI</text>
      <rect x="122" y="9" width="10" height="10" rx="2" fill="#ff2e88"/>
      <text x="137" y="18" class="mono" font-size="9.5" fill="#8b949e">TOKYO</text>
      <rect x="186" y="9" width="10" height="10" rx="2" fill="#10b981"/>
      <text x="201" y="18" class="mono" font-size="9.5" fill="#8b949e">SINGAPORE</text>
      <rect x="274" y="9" width="10" height="10" rx="2" fill="#7dd3fc"/>
      <text x="289" y="18" class="mono" font-size="9.5" fill="#8b949e">DUBAI</text>
      <rect x="336" y="9" width="10" height="10" rx="2" fill="#fbbf24"/>
      <text x="351" y="18" class="mono" font-size="9.5" fill="#8b949e">GLOBAL</text>
    </g>"""
    )

    safe_user = escape(username)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 540" width="100%" height="540">
  <defs>
    <linearGradient id="skyGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#050814"/>
      <stop offset="55%" stop-color="#0a1328"/>
      <stop offset="100%" stop-color="#0d1b36"/>
    </linearGradient>
    <radialGradient id="cityAura" cx="52%" cy="56%" r="48%">
      <stop offset="0%" stop-color="#00e5ff" stop-opacity="0.16"/>
      <stop offset="55%" stop-color="#00ffa3" stop-opacity="0.06"/>
      <stop offset="100%" stop-color="#050814" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="beamCyan" x1="0%" y1="100%" x2="0%" y2="0%">
      <stop offset="0%" stop-color="#00e5ff" stop-opacity="0.32"/>
      <stop offset="100%" stop-color="#00e5ff" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="beamEmerald" x1="0%" y1="100%" x2="0%" y2="0%">
      <stop offset="0%" stop-color="#00ffa3" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#00ffa3" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="hudBorder" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#00e5ff"/>
      <stop offset="50%" stop-color="#00ffa3"/>
      <stop offset="100%" stop-color="#8b5cf6"/>
    </linearGradient>
    <filter id="beaconGlow" x="-80%" y="-80%" width="260%" height="260%">
      <feGaussianBlur stdDeviation="2.5" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
    <clipPath id="frameClip">
      <rect x="2" y="2" width="1096" height="536" rx="14"/>
    </clipPath>
  </defs>

  <style>
    .mono {{
      font-family: 'Fira Code', 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .island-float {{
      animation: floatIsland 6.5s ease-in-out infinite;
    }}
    .beacon {{
      animation: beaconBlink 1.6s ease-in-out infinite;
    }}
    .twinkle {{
      animation: winTwinkle 3.8s ease-in-out infinite alternate;
    }}
    .water-shimmer {{
      animation: shimmer 5s ease-in-out infinite alternate;
    }}
    .searchlight-l {{
      transform-origin: 420px 255px;
      animation: sweepLeft 9s ease-in-out infinite alternate;
    }}
    .searchlight-r {{
      transform-origin: 720px 310px;
      animation: sweepRight 11s ease-in-out infinite alternate;
    }}
    .traffic-pulse {{
      animation: trafficFlow 4.5s linear infinite;
    }}
    .sky-cruiser {{
      animation: cruiserFly 14s linear infinite;
    }}
    @keyframes floatIsland {{
      0%, 100% {{ transform: translateY(0px); }}
      50% {{ transform: translateY(-6px); }}
    }}
    @keyframes beaconBlink {{
      0%, 100% {{ opacity: 1; }}
      50% {{ opacity: 0.12; }}
    }}
    @keyframes winTwinkle {{
      0% {{ opacity: 0.95; }}
      100% {{ opacity: 0.30; }}
    }}
    @keyframes shimmer {{
      0% {{ opacity: 0.25; }}
      100% {{ opacity: 0.58; }}
    }}
    @keyframes sweepLeft {{
      0% {{ transform: rotate(-22deg); }}
      100% {{ transform: rotate(24deg); }}
    }}
    @keyframes sweepRight {{
      0% {{ transform: rotate(20deg); }}
      100% {{ transform: rotate(-26deg); }}
    }}
    @keyframes trafficFlow {{
      from {{ stroke-dashoffset: 82; }}
      to {{ stroke-dashoffset: 0; }}
    }}
    @keyframes cruiserFly {{
      0% {{ transform: translate(60px, 128px); opacity: 0; }}
      10% {{ opacity: 1; }}
      90% {{ opacity: 1; }}
      100% {{ transform: translate(1040px, 212px); opacity: 0; }}
    }}
  </style>

  <g clip-path="url(#frameClip)">
    <rect x="0" y="0" width="1100" height="540" fill="url(#skyGrad)"/>
    <rect x="0" y="0" width="1100" height="540" fill="url(#cityAura)"/>

    <!-- Night Sky Stars -->
    <g>{"".join(stars)}</g>

    <!-- Floating 3D Diorama Island -->
    <g class="island-float">
      <!-- Hudson / East River Glow Halo -->
      <polygon class="water-shimmer" points="{_pts([w_n, w_e, w_s, w_w])}" fill="#00e5ff" fill-opacity="0.10" stroke="#00e5ff" stroke-width="0.8" stroke-opacity="0.35"/>

      <!-- Manhattan Island Foundation Slab -->
      <polygon points="{_pts([i_w, i_s, b_s, b_w])}" fill="#0c1526" stroke="#1e3252" stroke-width="0.8"/>
      <polygon points="{_pts([i_s, i_e, b_e, b_s])}" fill="#080f1d" stroke="#1e3252" stroke-width="0.8"/>
      <polygon points="{_pts([i_n, i_e, i_s, i_w])}" fill="#0e1729" stroke="#1e3252" stroke-width="1"/>

      <!-- Illuminated Street Grid -->
      <g>{"".join(streets)}</g>

      <!-- 3D Isometric Contribution Structures -->
      <g>{"".join(building_elements)}</g>
      {atmosphere_svg}
    </g>

    <!-- Top-Left Telemetry HUD -->
    <g transform="translate(24, 22)">
      <rect x="0" y="0" width="538" height="62" rx="8" fill="#070d1a" fill-opacity="0.82" stroke="#1f3557" stroke-width="1"/>
      <circle class="beacon" cx="18" cy="22" r="4" fill="#00ffa3"/>
      <text x="30" y="26" class="mono" font-size="12" font-weight="700" fill="#00e5ff" letter-spacing="1.1">{hud_title}</text>
      <text x="16" y="47" class="mono" font-size="11" fill="#c9d1d9">@{safe_user}  |  <tspan fill="#00ffa3">{total_commits}</tspan> COMMITS  |  <tspan fill="#00e5ff">{active_towers}</tspan> {unit_label}  |  PEAK: <tspan fill="#ffd166">{max_count}</tspan>/DAY</text>
    </g>

    <!-- Bottom-Right Legend -->
{legend_svg}
  </g>

  <rect x="2" y="2" width="1096" height="536" rx="14" fill="none" stroke="url(#hudBorder)" stroke-width="1.3" opacity="0.55"/>
</svg>
"""


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for generating the 3D contribution skyline SVG.

    :param argv: Optional list of CLI arguments.
    :returns: Process exit code (``0`` on success).

    Usage example::

        raise SystemExit(main(["--username", "jeremylanes", "--style", "manhattan", "--output", "assets/manhattan-skyline.svg"]))
    """
    parser = argparse.ArgumentParser(
        description="Generate a 3D isometric Manhattan or classic blocks contribution SVG."
    )
    parser.add_argument("--username", required=True, help="GitHub username")
    parser.add_argument(
        "--style",
        choices=("manhattan", "blocks"),
        default="manhattan",
        help="Visual rendering style",
    )
    parser.add_argument(
        "--output",
        default="assets/manhattan-skyline.svg",
        help="Destination SVG file path",
    )
    args = parser.parse_args(argv)

    token = os.getenv("GITHUB_TOKEN")
    weeks = fetch_contributions(args.username, token=token)
    svg = build_skyline_svg(weeks, username=args.username, style=args.style)

    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        handle.write(svg)
    print(f"Generated {args.style} 3D skyline at {args.output} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
