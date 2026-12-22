"""Generate a realistic 3D isometric architectural contribution skyline SVG.

This module fetches a user's GitHub contribution calendar (via the GitHub
GraphQL API when ``GITHUB_TOKEN`` is available, or the public contributions
HTML endpoint as a fallback) and renders each active day as a detailed
architectural building inspired by real-world landmarks from New York,
Miami, Chicago, Paris, London, Singapore, and Tokyo.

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

ARCHETYPES_BY_TIER: dict[str, tuple[str, ...]] = {
    "brownstone": ("nyc_brownstone", "paris_haussmann", "miami_stucco"),
    "midrise": ("chicago_bronze", "miami_condo", "midtown_limestone"),
    "highrise": ("glass_curtain", "rockefeller_deco", "singapore_terrace", "citigroup_slant"),
    "supertall": ("empire_state", "willis_tower", "modern_glass_tower", "champagne_supertall"),
}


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

    :param week: Week column coordinate along the city's long axis.
    :param day: Weekday row coordinate along the city's short axis.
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
    """Map a daily contribution count to an architectural height tier.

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


def select_building_archetype(tier: str, seed_key: str) -> str:
    """Deterministically select a real-world architectural archetype for a tier.

    :param tier: Building height tier from :func:`classify_building_tier`.
    :param seed_key: Deterministic seed string (typically the ISO date).
    :returns: Archetype identifier (e.g. ``"nyc_brownstone"``, ``"willis_tower"``).

    Usage example::

        style = select_building_archetype("supertall", "2026-07-04")
    """
    options = ARCHETYPES_BY_TIER.get(tier, ("park",))
    idx = int(_seed_float(f"arch-{seed_key}") * len(options)) % len(options)
    return options[idx]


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
                "User-Agent": "architectural-skyline-generator",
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
    stroke: str = "#1a1e24",
    offset_w: float = 0.0,
    offset_d: float = 0.0,
) -> list[str]:
    """Render an isometric 3D rectangular volume as three shaded SVG polygons.

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Footprint fraction within the ``1x1`` lot.
    :param base_z: Starting elevation in pixels.
    :param height: Vertical extrusion height in pixels.
    :param left_fill: Sunlit south-west facade fill color.
    :param right_fill: Shaded south-east facade fill color.
    :param top_fill: Rooftop face fill color.
    :param stroke: Crisp architectural edge stroke color.
    :param offset_w: Optional horizontal lot offset along week axis.
    :param offset_d: Optional horizontal lot offset along day axis.
    :returns: List of SVG ``<polygon>`` strings.

    Usage example::

        polys = _render_box(4, 2, 0.8, 0.0, 36.0, "#c8c0b4", "#9e968a", "#dbd4c8")
    """
    margin = (1.0 - size) / 2.0
    w0 = week + margin + offset_w
    w1 = week + 1.0 - margin + offset_w
    d0 = day + margin + offset_d
    d1 = day + 1.0 - margin + offset_d
    top_z = base_z + height

    p_n = iso_project(w0, d0, top_z)
    p_e = iso_project(w1, d0, top_z)
    p_s = iso_project(w1, d1, top_z)
    p_w = iso_project(w0, d1, top_z)

    b_e = iso_project(w1, d0, base_z)
    b_s = iso_project(w1, d1, base_z)
    b_w = iso_project(w0, d1, base_z)

    return [
        f'<polygon points="{_pts([p_w, p_s, b_s, b_w])}" fill="{left_fill}" stroke="{stroke}" stroke-width="0.4"/>',
        f'<polygon points="{_pts([p_s, p_e, b_e, b_s])}" fill="{right_fill}" stroke="{stroke}" stroke-width="0.4"/>',
        f'<polygon points="{_pts([p_n, p_e, p_s, p_w])}" fill="{top_fill}" stroke="{stroke}" stroke-width="0.4"/>',
    ]


def _render_parapet_roof(
    week: float,
    day: float,
    size: float,
    roof_z: float,
    deck_fill: str = "#4f545c",
) -> list[str]:
    """Render a recessed concrete/gravel rooftop deck inside a parapet rim.

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Building footprint fraction.
    :param roof_z: Elevation of the rooftop surface.
    :param deck_fill: Recessed roof deck fill color.
    :returns: List of SVG markup strings for the recessed roof.

    Usage example::

        roof = _render_parapet_roof(5, 2, 0.82, 48.0)
    """
    inner = size * 0.76
    margin = (1.0 - inner) / 2.0
    w0, w1 = week + margin, week + 1.0 - margin
    d0, d1 = day + margin, day + 1.0 - margin
    pts = [
        iso_project(w0, d0, roof_z),
        iso_project(w1, d0, roof_z),
        iso_project(w1, d1, roof_z),
        iso_project(w0, d1, roof_z),
    ]
    return [f'<polygon points="{_pts(pts)}" fill="{deck_fill}" stroke="#2b3038" stroke-width="0.35"/>']


def _render_rooftop_hvac(week: float, day: float, size: float, roof_z: float) -> list[str]:
    """Render realistic rooftop mechanical penthouse and HVAC chiller units.

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Building footprint fraction.
    :param roof_z: Elevation of the rooftop surface.
    :returns: List of SVG markup strings for rooftop equipment.

    Usage example::

        hvac = _render_rooftop_hvac(5, 2, 0.82, 48.0)
    """
    parts: list[str] = []
    # Main elevator bulkhead / mechanical penthouse
    parts.extend(
        _render_box(
            week, day, size * 0.38, roof_z, 3.8,
            "#8d9299", "#696e75", "#aeb3ba",
            stroke="#2a2f36", offset_w=-0.08, offset_d=-0.06,
        )
    )
    # Secondary HVAC chiller unit
    parts.extend(
        _render_box(
            week, day, size * 0.18, roof_z, 2.2,
            "#a4aab0", "#7c828a", "#c2c7cc",
            stroke="#2a2f36", offset_w=0.14, offset_d=0.12,
        )
    )
    return parts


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
    stroke: str = "#1a1e24",
) -> list[str]:
    """Render an architectural tower with a clean 45-degree sloped roof (Citigroup style).

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Footprint fraction within the ``1x1`` lot.
    :param base_z: Base elevation in pixels.
    :param low_h: Lower roof edge height above ``base_z``.
    :param high_h: Higher roof edge height above ``base_z``.
    :param left_fill: Sunlit south-west facade color.
    :param right_fill: Shaded south-east facade color.
    :param roof_fill: Sloped aluminum/glass roof fill color.
    :param stroke: Edge stroke color.
    :returns: List of SVG ``<polygon>`` strings.

    Usage example::

        polys = _render_slanted_box(3, 5, 0.8, 0.0, 52.0, 68.0, "#c8ccd1", "#9ca2ab", "#dfe3e8")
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
        f'<polygon points="{_pts([p_w, p_s, b_s, b_w])}" fill="{left_fill}" stroke="{stroke}" stroke-width="0.4"/>',
        f'<polygon points="{_pts([p_s, p_e, b_e, b_s])}" fill="{right_fill}" stroke="{stroke}" stroke-width="0.4"/>',
        f'<polygon points="{_pts([p_n, p_e, p_s, p_w])}" fill="{roof_fill}" stroke="{stroke}" stroke-width="0.45"/>',
    ]


def _render_facade_windows(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    seed_key: str,
    glass_sun: str = "#384b5c",
    glass_shade: str = "#263442",
    warm_lit: str = "#ebd4a7",
    cols: int = 3,
    band_mode: bool = False,
) -> list[str]:
    """Render realistic architectural window bays or continuous glass ribbon bands.

    :param week: Grid week coordinate of the lot.
    :param day: Grid weekday coordinate of the lot.
    :param size: Building footprint fraction.
    :param base_z: Base elevation of this section.
    :param height: Height of this section.
    :param seed_key: Deterministic seed string.
    :param glass_sun: Reflective window glass color on the sunlit facade.
    :param glass_shade: Reflective window glass color on the shaded facade.
    :param warm_lit: Subtle warm interior office lighting tint.
    :param cols: Number of architectural window bays per facade.
    :param band_mode: If ``True``, renders sleek horizontal ribbon glass bands.
    :returns: List of SVG ``<polygon>`` strings.

    Usage example::

        wins = _render_facade_windows(5, 3, 0.82, 0.0, 48.0, "2026-04-12")
    """
    step = 4.6 if band_mode else 5.2
    floors = max(1, int((height - 4.0) // step))
    margin = (1.0 - size) / 2.0
    w0, w1 = week + margin, week + 1.0 - margin
    d0, d1 = day + margin, day + 1.0 - margin
    elements: list[str] = []

    for floor in range(floors):
        z0 = base_z + 2.8 + floor * step
        z1 = z0 + (2.3 if band_mode else 2.6)
        if z1 >= base_z + height - 1.8:
            break

        if band_mode:
            # Continuous horizontal architectural curtain-wall ribbon
            lw0, lw1 = w0 + (w1 - w0) * 0.06, w0 + (w1 - w0) * 0.94
            rd0, rd1 = d0 + (d1 - d0) * 0.06, d0 + (d1 - d0) * 0.94
            l_fill = warm_lit if _seed_float(f"{seed_key}-bL-{floor}") > 0.82 else glass_sun
            r_fill = warm_lit if _seed_float(f"{seed_key}-bR-{floor}") > 0.86 else glass_shade
            pts_l = [
                iso_project(lw0, d1, z1), iso_project(lw1, d1, z1),
                iso_project(lw1, d1, z0), iso_project(lw0, d1, z0),
            ]
            pts_r = [
                iso_project(w1, rd0, z1), iso_project(w1, rd1, z1),
                iso_project(w1, rd1, z0), iso_project(w1, rd0, z0),
            ]
            elements.append(f'<polygon points="{_pts(pts_l)}" fill="{l_fill}" opacity="0.88"/>')
            elements.append(f'<polygon points="{_pts(pts_r)}" fill="{r_fill}" opacity="0.88"/>')
            continue

        for col in range(cols):
            t0 = (col + 0.18) / cols
            t1 = (col + 0.82) / cols
            lw0, lw1 = w0 + (w1 - w0) * t0, w0 + (w1 - w0) * t1
            rd0, rd1 = d0 + (d1 - d0) * t0, d0 + (d1 - d0) * t1

            l_fill = warm_lit if _seed_float(f"{seed_key}-L-{floor}-{col}") > 0.78 else glass_sun
            r_fill = warm_lit if _seed_float(f"{seed_key}-R-{floor}-{col}") > 0.82 else glass_shade

            pts_l = [
                iso_project(lw0, d1, z1), iso_project(lw1, d1, z1),
                iso_project(lw1, d1, z0), iso_project(lw0, d1, z0),
            ]
            pts_r = [
                iso_project(w1, rd0, z1), iso_project(w1, rd1, z1),
                iso_project(w1, rd1, z0), iso_project(w1, rd0, z0),
            ]
            elements.append(f'<polygon points="{_pts(pts_l)}" fill="{l_fill}" opacity="0.9"/>')
            elements.append(f'<polygon points="{_pts(pts_r)}" fill="{r_fill}" opacity="0.9"/>')

    return elements


def _render_building(week: int, day: int, entry: ContributionDay, max_count: int) -> list[str]:
    """Render a realistic architectural city lot scaled by daily contributions.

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
        if roll > 0.82:
            # Paved stone urban plaza with minimalist reflection pool
            plaza = _render_box(week, day, 0.88, 0.0, 1.2, "#7c8087", "#61656b", "#92969e", stroke="#2d3138")
            plaza.extend(_render_box(week, day, 0.46, 1.2, 0.4, "#4b6b82", "#3a5469", "#5c8099", stroke="none"))
            return plaza
        # Realistic Central Park lawn + multi-toned leafy tree clusters
        lot = _render_box(week, day, 0.88, 0.0, 1.5, "#3e633c", "#2e4d2d", "#4f7a4b", stroke="#23292e")
        if roll > 0.28:
            t1x, t1y = iso_project(week + 0.36, day + 0.42, 3.2)
            t2x, t2y = iso_project(week + 0.62, day + 0.56, 3.8)
            lot.append(f'<circle cx="{t1x}" cy="{t1y}" r="2.6" fill="#355933"/>')
            lot.append(f'<circle cx="{t2x}" cy="{t2y}" r="2.2" fill="#5d8c56"/>')
        return lot

    peak = max(max_count, 1)
    norm = math.sqrt(entry.count / peak)
    arch = select_building_archetype(tier, entry.date)
    el: list[str] = []

    # --- LOW-RISE: NYC Brick Brownstone, Paris Haussmann, Miami Stucco ---
    if arch == "nyc_brownstone":
        h = 14.0 + norm * 14.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#9c5646", "#733c30", "#b57464"))
        el.extend(_render_parapet_roof(week, day, 0.82, h, "#524a46"))
        el.extend(_render_facade_windows(week, day, 0.82, 0.0, h, entry.date, "#2b3036", "#1d2126", "#f0d9a8", cols=3))
        # Iconic NYC wooden rooftop water tank
        el.extend(_render_box(week, day, 0.24, h, 4.6, "#8c6b4f", "#664c37", "#a68365", offset_w=-0.12, offset_d=-0.10))
        return el

    if arch == "paris_haussmann":
        h = 13.0 + norm * 13.0
        # Cream limestone body + classic Parisian zinc mansard upper floor
        el.extend(_render_box(week, day, 0.84, 0.0, h, "#d6cfc2", "#b0a899", "#e6e0d5"))
        el.extend(_render_facade_windows(week, day, 0.84, 0.0, h, entry.date, "#34414f", "#252f3b", "#f2dfa8", cols=3))
        el.extend(_render_box(week, day, 0.76, h, 4.8, "#56606e", "#3d4552", "#697485"))
        el.extend(_render_parapet_roof(week, day, 0.76, h + 4.8, "#47505c"))
        return el

    if arch == "miami_stucco":
        h = 14.0 + norm * 16.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#e3dfd5", "#bfb9ad", "#f0ece4"))
        el.extend(_render_facade_windows(week, day, 0.82, 0.0, h, entry.date, "#5b8994", "#3f6770", "#f5e3ba", cols=3, band_mode=True))
        el.extend(_render_parapet_roof(week, day, 0.82, h, "#879199"))
        # Rooftop coastal terrace pool
        el.extend(_render_box(week, day, 0.36, h, 0.7, "#5aa3b0", "#45838f", "#73bfd0", stroke="none"))
        return el

    # --- MID-RISE: Chicago Bronze (Seagram), Miami Ocean Condo, Midtown Limestone ---
    if arch == "chicago_bronze":
        h = 26.0 + norm * 30.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#6b5a4b", "#4a3d32", "#827060"))
        el.extend(_render_facade_windows(week, day, 0.82, 0.0, h, entry.date, "#382f28", "#241e19", "#e8cf99", cols=3))
        el.extend(_render_parapet_roof(week, day, 0.82, h, "#45403b"))
        el.extend(_render_rooftop_hvac(week, day, 0.82, h))
        return el

    if arch == "miami_condo":
        h = 28.0 + norm * 32.0
        el.extend(_render_box(week, day, 0.80, 0.0, h, "#d9d7d0", "#b5b2aa", "#ebe9e2"))
        # Crisp recessed seafoam glass + white cantilevered balcony slabs
        el.extend(_render_facade_windows(week, day, 0.80, 0.0, h, entry.date, "#5b8c99", "#3f6873", "#f2e1b8", band_mode=True))
        for z in range(6, int(h) - 2, 7):
            el.extend(_render_box(week, day, 0.85, float(z), 1.1, "#ebe8e0", "#c9c5bc", "#f7f5f0", stroke="#8a877f"))
        el.extend(_render_parapet_roof(week, day, 0.80, h, "#7f878f"))
        el.extend(_render_box(week, day, 0.34, h, 0.8, "#58a6b8", "#438494", "#70bdd0", stroke="none"))
        return el

    if arch == "midtown_limestone":
        h = 26.0 + norm * 30.0
        el.extend(_render_box(week, day, 0.84, 0.0, h, "#c9c1b2", "#9e9687", "#dbd4c8"))
        el.extend(_render_facade_windows(week, day, 0.84, 0.0, h, entry.date, "#35424f", "#242e38", "#edd6a4", cols=3))
        el.extend(_render_parapet_roof(week, day, 0.84, h, "#595753"))
        el.extend(_render_rooftop_hvac(week, day, 0.84, h))
        return el

    # --- HIGH-RISE: Glass Curtain Wall, Rockefeller Art Deco, Singapore Terrace, Citigroup Slant ---
    if arch == "glass_curtain":
        h = 44.0 + norm * 36.0
        el.extend(_render_box(week, day, 0.82, 0.0, h, "#7d96a8", "#587082", "#9bb2c2"))
        el.extend(_render_facade_windows(week, day, 0.82, 0.0, h, entry.date, "#486073", "#314454", "#f0dbb0", band_mode=True))
        el.extend(_render_parapet_roof(week, day, 0.82, h, "#464e57"))
        el.extend(_render_rooftop_hvac(week, day, 0.82, h))
        return el

    if arch == "rockefeller_deco":
        h1 = 30.0 + norm * 24.0
        h2 = 22.0 + norm * 18.0
        el.extend(_render_box(week, day, 0.86, 0.0, h1, "#cfc7b8", "#a69e8f", "#e0d9cc"))
        el.extend(_render_facade_windows(week, day, 0.86, 0.0, h1, entry.date, "#3b4754", "#28313b", "#f0d8a8", cols=3))
        el.extend(_render_parapet_roof(week, day, 0.86, h1, "#66625c"))
        el.extend(_render_box(week, day, 0.62, h1, h2, "#d9d2c5", "#b0a89b", "#ebe5da"))
        el.extend(_render_facade_windows(week, day, 0.62, h1, h2, f"{entry.date}-r2", "#3b4754", "#28313b", "#f0d8a8", cols=2))
        el.extend(_render_parapet_roof(week, day, 0.62, h1 + h2, "#595752"))
        el.extend(_render_rooftop_hvac(week, day, 0.62, h1 + h2))
        return el

    if arch == "singapore_terrace":
        h1 = 24.0 + norm * 20.0
        h2 = 24.0 + norm * 20.0
        el.extend(_render_box(week, day, 0.84, 0.0, h1, "#9aa5ad", "#737e87", "#b5bfc7"))
        el.extend(_render_facade_windows(week, day, 0.84, 0.0, h1, entry.date, "#496370", "#324752", "#f0dbb0", band_mode=True))
        # Mid-tower landscaped green sky-garden deck
        el.extend(_render_box(week, day, 0.86, h1, 4.0, "#466e44", "#325231", "#5a8a57"))
        el.extend(_render_box(week, day, 0.68, h1 + 4.0, h2, "#a8b3ba", "#7f8b94", "#c3cdd4"))
        el.extend(_render_facade_windows(week, day, 0.68, h1 + 4.0, h2, f"{entry.date}-s2", "#496370", "#324752", "#f0dbb0", band_mode=True))
        el.extend(_render_parapet_roof(week, day, 0.68, h1 + 4.0 + h2, "#4c704a"))
        return el

    if arch == "citigroup_slant":
        low_h = 44.0 + norm * 30.0
        high_h = low_h + 15.0
        el.extend(_render_slanted_box(week, day, 0.82, 0.0, low_h, high_h, "#c7ccd1", "#9ba2ab", "#dfe4e8"))
        el.extend(_render_facade_windows(week, day, 0.82, 0.0, low_h - 2.0, entry.date, "#4d5c6b", "#36424f", "#f0dbb0", band_mode=True))
        return el

    # --- SUPERTALL LANDMARKS: Empire State, Willis Tower, Modern Glass, Champagne Supertall ---
    if arch == "willis_tower":
        # Chicago Willis (Sears) Tower: dark anodized aluminum bundled-tube setbacks
        t1 = 46.0 + norm * 34.0
        t2 = 26.0 + norm * 20.0
        t3 = 16.0 + norm * 12.0
        el.extend(_render_box(week, day, 0.88, 0.0, t1, "#3b4048", "#272b30", "#4f555e"))
        el.extend(_render_facade_windows(week, day, 0.88, 0.0, t1, entry.date, "#22262b", "#181b1f", "#e6cf9e", band_mode=True))
        el.extend(_render_box(week, day, 0.66, t1, t2, "#434952", "#2d3138", "#59606b", offset_w=-0.05))
        el.extend(_render_facade_windows(week, day, 0.66, t1, t2, f"{entry.date}-w2", "#22262b", "#181b1f", "#e6cf9e", band_mode=True))
        el.extend(_render_box(week, day, 0.44, t1 + t2, t3, "#4d545e", "#343940", "#656d78", offset_w=-0.08))
        el.extend(_render_parapet_roof(week, day, 0.44, t1 + t2 + t3, "#363b42"))
        return el

    if arch == "modern_glass_tower":
        # Hudson Yards / One WTC inspired clean stepped silver-glass supertall
        t1 = 44.0 + norm * 32.0
        t2 = 28.0 + norm * 22.0
        t3 = 16.0 + norm * 12.0
        el.extend(_render_box(week, day, 0.86, 0.0, t1, "#879ead", "#617887", "#a6bcc9"))
        el.extend(_render_facade_windows(week, day, 0.86, 0.0, t1, entry.date, "#4e6778", "#374c5c", "#f2dfb6", band_mode=True))
        el.extend(_render_box(week, day, 0.66, t1, t2, "#97aebd", "#6e8696", "#b6cbd9"))
        el.extend(_render_facade_windows(week, day, 0.66, t1, t2, f"{entry.date}-m2", "#4e6778", "#374c5c", "#f2dfb6", band_mode=True))
        el.extend(_render_box(week, day, 0.48, t1 + t2, t3, "#acc2d1", "#8098a8", "#cadce8"))
        el.extend(_render_parapet_roof(week, day, 0.48, t1 + t2 + t3, "#556470"))
        el.extend(_render_rooftop_hvac(week, day, 0.48, t1 + t2 + t3))
        return el

    if arch == "champagne_supertall":
        # Warm champagne-gold & bronze luxury Midtown / Dubai / Miami supertall
        t1 = 42.0 + norm * 32.0
        t2 = 26.0 + norm * 20.0
        t3 = 16.0 + norm * 12.0
        el.extend(_render_box(week, day, 0.86, 0.0, t1, "#b8a890", "#8f806b", "#cfc0a9"))
        el.extend(_render_facade_windows(week, day, 0.86, 0.0, t1, entry.date, "#594e40", "#3d352b", "#f5e2b5", band_mode=True))
        el.extend(_render_box(week, day, 0.64, t1, t2, "#c4b49c", "#998a74", "#dbd0bc"))
        el.extend(_render_facade_windows(week, day, 0.64, t1, t2, f"{entry.date}-c2", "#594e40", "#3d352b", "#f5e2b5", band_mode=True))
        el.extend(_render_box(week, day, 0.44, t1 + t2, t3, "#d4c5ae", "#a89983", "#e8dcc8"))
        el.extend(_render_parapet_roof(week, day, 0.44, t1 + t2 + t3, "#6e6559"))
        return el

    # Classic NYC Empire State limestone Art Deco supertall (clean stepped crown, no sharp spike)
    t1 = 44.0 + norm * 32.0
    t2 = 24.0 + norm * 18.0
    t3 = 14.0 + norm * 12.0
    t4 = 8.0 + norm * 6.0
    el.extend(_render_box(week, day, 0.88, 0.0, t1, "#d4ccbe", "#aba395", "#e6dfd3"))
    el.extend(_render_facade_windows(week, day, 0.88, 0.0, t1, entry.date, "#3f4b57", "#2b3540", "#f2dcac", cols=3))
    el.extend(_render_parapet_roof(week, day, 0.88, t1, "#6b665f"))
    el.extend(_render_box(week, day, 0.66, t1, t2, "#dcd5c8", "#b3aba0", "#ede7dc"))
    el.extend(_render_facade_windows(week, day, 0.66, t1, t2, f"{entry.date}-e2", "#3f4b57", "#2b3540", "#f2dcac", cols=2))
    el.extend(_render_box(week, day, 0.44, t1 + t2, t3, "#e3ddd2", "#bab3a8", "#f2ede4"))
    el.extend(_render_box(week, day, 0.26, t1 + t2 + t3, t4, "#c8ccd1", "#9ca2ab", "#dfe3e8"))
    return el


def _render_block(week: int, day: int, entry: ContributionDay, max_count: int) -> list[str]:
    """Render a single classic 3D isometric green contribution block.

    :param week: Week index along the grid length.
    :param day: Weekday index across the grid width.
    :param entry: Contribution data for this cell.
    :param max_count: Maximum daily contributions across the calendar.
    :returns: List of SVG markup strings for this block.

    Usage example::

        svg_parts = _render_block(12, 4, ContributionDay("2026-03-10", 9, 4), 14)
    """
    if entry.count <= 0:
        return _render_box(week, day, 0.84, 0.0, 2.2, "#1f2933", "#151c24", "#273340", stroke="#11161c")

    peak = max(max_count, 1)
    ratio = entry.count / peak
    height = 10.0 + math.sqrt(ratio) * 98.0

    if ratio >= 0.72:
        left, right, top = "#2da44e", "#1f7a38", "#39d353"
    elif ratio >= 0.42:
        left, right, top = "#238636", "#196127", "#26a641"
    elif ratio >= 0.18:
        left, right, top = "#196c2e", "#104c20", "#006d32"
    else:
        left, right, top = "#0e4429", "#092e1b", "#145333"

    return _render_box(week, day, 0.84, 0.0, height, left, right, top, stroke="#0d1117")


def build_skyline_svg(
    weeks: list[list[ContributionDay]],
    username: str,
    style: str = "manhattan",
) -> str:
    """Build the complete realistic 3D architectural skyline SVG document.

    :param weeks: Weekly contribution rows (typically 52 or 53 weeks).
    :param username: GitHub username displayed in the caption plaque.
    :param style: Visual style, either ``"manhattan"`` (realistic architectural
        landmarks) or ``"blocks"`` (classic 3D isometric green blocks).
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

    island_span_w = (num_weeks + num_days) * (TILE_W / 2.0)
    origin_x = (1100.0 - island_span_w) / 2.0 + num_days * (TILE_W / 2.0)
    origin_y = 172.0

    global ORIGIN_X, ORIGIN_Y
    ORIGIN_X, ORIGIN_Y = origin_x, origin_y

    # Realistic concrete & granite city island plinth
    pad = 0.65
    i_n = iso_project(-pad, -pad, 0)
    i_e = iso_project(num_weeks + pad, -pad, 0)
    i_s = iso_project(num_weeks + pad, num_days + pad, 0)
    i_w = iso_project(-pad, num_days + pad, 0)
    slab_depth = 15.0
    b_e = iso_project(num_weeks + pad, -pad, -slab_depth)
    b_s = iso_project(num_weeks + pad, num_days + pad, -slab_depth)
    b_w = iso_project(-pad, num_days + pad, -slab_depth)

    # Subtle Hudson / East River steel-blue water perimeter
    w_pad = 1.65
    w_n = iso_project(-w_pad, -w_pad, -slab_depth - 2)
    w_e = iso_project(num_weeks + w_pad, -w_pad, -slab_depth - 2)
    w_s = iso_project(num_weeks + w_pad, num_days + w_pad, -slab_depth - 2)
    w_w = iso_project(-w_pad, num_days + w_pad, -slab_depth - 2)

    # Realistic asphalt streets & light-grey sidewalk grid lines
    streets: list[str] = []
    for w in range(0, num_weeks + 1, 2):
        p1 = iso_project(w, 0, 0.2)
        p2 = iso_project(w, num_days, 0.2)
        streets.append(
            f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" '
            f'stroke="#6b7078" stroke-width="0.55" opacity="0.38"/>'
        )
    for d in range(0, num_days + 1):
        p1 = iso_project(0, d, 0.2)
        p2 = iso_project(num_weeks, d, 0.2)
        streets.append(
            f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" '
            f'stroke="#6b7078" stroke-width="0.55" opacity="0.38"/>'
        )

    render_fn = _render_block if style == "blocks" else _render_building
    building_elements: list[str] = []
    for w_idx, week in enumerate(weeks):
        for d_idx, entry in enumerate(week):
            building_elements.extend(render_fn(w_idx, d_idx, entry, max_count))

    hud_title = (
        "3D CONTRIBUTION BLOCKS"
        if style == "blocks"
        else "ARCHITECTURAL CONTRIBUTION SKYLINE"
    )
    unit_label = "BLOCKS" if style == "blocks" else "BUILDINGS"
    legend_svg = (
        """    <g transform="translate(808, 492)">
      <rect x="0" y="0" width="268" height="28" rx="6" fill="#141920" fill-opacity="0.88" stroke="#30363d" stroke-width="1"/>
      <text x="14" y="18" class="mono" font-size="9.5" fill="#8b949e">LESS</text>
      <rect x="52" y="9" width="12" height="10" rx="2" fill="#273340"/>
      <rect x="70" y="9" width="12" height="10" rx="2" fill="#0e4429"/>
      <rect x="88" y="9" width="12" height="10" rx="2" fill="#006d32"/>
      <rect x="106" y="9" width="12" height="10" rx="2" fill="#26a641"/>
      <rect x="124" y="9" width="12" height="10" rx="2" fill="#39d353"/>
      <text x="146" y="18" class="mono" font-size="9.5" fill="#8b949e">MORE COMMITS</text>
    </g>"""
        if style == "blocks"
        else """    <g transform="translate(690, 492)">
      <rect x="0" y="0" width="386" height="28" rx="6" fill="#141920" fill-opacity="0.88" stroke="#30363d" stroke-width="1"/>
      <rect x="12" y="9" width="10" height="10" rx="2" fill="#9c5646"/>
      <text x="27" y="18" class="mono" font-size="9.5" fill="#c9d1d9">BRICK</text>
      <rect x="72" y="9" width="10" height="10" rx="2" fill="#d6cfc2"/>
      <text x="87" y="18" class="mono" font-size="9.5" fill="#c9d1d9">LIMESTONE</text>
      <rect x="158" y="9" width="10" height="10" rx="2" fill="#7d96a8"/>
      <text x="173" y="18" class="mono" font-size="9.5" fill="#c9d1d9">GLASS</text>
      <rect x="220" y="9" width="10" height="10" rx="2" fill="#6b5a4b"/>
      <text x="235" y="18" class="mono" font-size="9.5" fill="#c9d1d9">BRONZE</text>
      <rect x="288" y="9" width="10" height="10" rx="2" fill="#4f7a4b"/>
      <text x="303" y="18" class="mono" font-size="9.5" fill="#c9d1d9">PARK</text>
    </g>"""
    )

    safe_user = escape(username)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 540" width="100%" height="540">
  <defs>
    <linearGradient id="studioBg" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#141920"/>
      <stop offset="55%" stop-color="#1b222c"/>
      <stop offset="100%" stop-color="#222a36"/>
    </linearGradient>
    <radialGradient id="sunWash" cx="28%" cy="22%" r="65%">
      <stop offset="0%" stop-color="#f5e6cc" stop-opacity="0.10"/>
      <stop offset="60%" stop-color="#9cb2c9" stop-opacity="0.04"/>
      <stop offset="100%" stop-color="#141920" stop-opacity="0"/>
    </radialGradient>
    <clipPath id="frameClip">
      <rect x="2" y="2" width="1096" height="536" rx="14"/>
    </clipPath>
  </defs>

  <style>
    .mono {{
      font-family: 'Fira Code', 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .sans {{
      font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, Helvetica, Arial, sans-serif;
    }}
    .island-float {{
      animation: gentleBreath 8s ease-in-out infinite;
    }}
    @keyframes gentleBreath {{
      0%, 100% {{ transform: translateY(0px); }}
      50% {{ transform: translateY(-4px); }}
    }}
  </style>

  <g clip-path="url(#frameClip)">
    <rect x="0" y="0" width="1100" height="540" fill="url(#studioBg)"/>
    <rect x="0" y="0" width="1100" height="540" fill="url(#sunWash)"/>

    <!-- Realistic Architectural Diorama Island -->
    <g class="island-float">
      <!-- Subtle River Perimeter -->
      <polygon points="{_pts([w_n, w_e, w_s, w_w])}" fill="#26384a" fill-opacity="0.45" stroke="#3a5269" stroke-width="0.8"/>

      <!-- Granite & Concrete City Foundation -->
      <polygon points="{_pts([i_w, i_s, b_s, b_w])}" fill="#454a52" stroke="#262a30" stroke-width="0.8"/>
      <polygon points="{_pts([i_s, i_e, b_e, b_s])}" fill="#2f333a" stroke="#262a30" stroke-width="0.8"/>
      <polygon points="{_pts([i_n, i_e, i_s, i_w])}" fill="#353a42" stroke="#535963" stroke-width="0.9"/>

      <!-- City Avenue & Sidewalk Grid -->
      <g>{"".join(streets)}</g>

      <!-- Realistic 3D Architectural Landmarks -->
      <g>{"".join(building_elements)}</g>
    </g>

    <!-- Minimalist Architectural Plaque -->
    <g transform="translate(24, 22)">
      <rect x="0" y="0" width="440" height="60" rx="8" fill="#141920" fill-opacity="0.88" stroke="#30363d" stroke-width="1"/>
      <text x="16" y="25" class="sans" font-size="13" font-weight="700" fill="#e6edf3" letter-spacing="1.2">{hud_title}</text>
      <text x="16" y="45" class="mono" font-size="11" fill="#8b949e">@{safe_user}  |  <tspan fill="#e6edf3">{total_commits}</tspan> COMMITS  |  <tspan fill="#e6edf3">{active_towers}</tspan> {unit_label}  |  PEAK <tspan fill="#e6edf3">{max_count}</tspan>/DAY</text>
    </g>

    <!-- Material Legend -->
{legend_svg}
  </g>

  <rect x="2" y="2" width="1096" height="536" rx="14" fill="none" stroke="#30363d" stroke-width="1.2"/>
</svg>
"""


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for generating the 3D architectural skyline SVG.

    :param argv: Optional list of CLI arguments.
    :returns: Process exit code (``0`` on success).

    Usage example::

        raise SystemExit(main(["--username", "jeremylanes", "--style", "manhattan", "--output", "assets/manhattan-skyline.svg"]))
    """
    parser = argparse.ArgumentParser(
        description="Generate a realistic 3D isometric architectural contribution skyline SVG."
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
    print(f"Generated {args.style} architectural skyline at {args.output} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
