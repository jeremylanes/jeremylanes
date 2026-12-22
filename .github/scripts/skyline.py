"""Generate a 3D isometric Blue-Hour Architectural Contribution Skyline SVG.

Combines realistic architectural materials and zoom-level rooftop details
(brick brownstones, limestone Art Deco, Miami oceanfront condos, Chicago
bronze/steel, glass curtain walls, sky-gardens) with lively twilight
atmosphere (twinkling lit windows, shimmering river water, golden avenue
traffic trails, and subtle rooftop lights).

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

ARCHETYPES_BY_TIER: dict[str, tuple[str, ...]] = {
    "brownstone": ("nyc_brownstone", "paris_haussmann", "miami_stucco"),
    "midrise": ("chicago_bronze", "miami_condo", "midtown_limestone"),
    "highrise": ("glass_curtain", "rockefeller_deco", "singapore_terrace", "citigroup_slant"),
    "supertall": ("empire_state", "willis_tower", "modern_glass_tower", "champagne_supertall"),
}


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


def classify_tier(count: int, max_count: int) -> str:
    """Map a daily contribution count to an architectural height tier."""
    if count <= 0:
        return "park"
    ratio = count / max(max_count, 1)
    if count >= 10 or ratio >= 0.78:
        return "supertall"
    if count >= 6 or ratio >= 0.48:
        return "highrise"
    if count >= 3 or ratio >= 0.22:
        return "midrise"
    return "brownstone"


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
    weeks: list[list[ContributionDay]] = []
    for i in range(0, len(days), 7):
        weeks.append([ContributionDay(d.date, d.count, j) for j, d in enumerate(days[i : i + 7])])
    return weeks


def _box(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    left: str,
    right: str,
    top: str,
    stroke: str = "#121721",
    ow: float = 0.0,
    od: float = 0.0,
) -> list[str]:
    """Render an isometric 3D rectangular architectural volume."""
    m = (1.0 - size) / 2.0
    w0, w1 = week + m + ow, week + 1.0 - m + ow
    d0, d1 = day + m + od, day + 1.0 - m + od
    tz = base_z + height

    pn, pe, ps, pw = (
        iso_project(w0, d0, tz),
        iso_project(w1, d0, tz),
        iso_project(w1, d1, tz),
        iso_project(w0, d1, tz),
    )
    be, bs, bw = iso_project(w1, d0, base_z), iso_project(w1, d1, base_z), iso_project(w0, d1, base_z)
    return [
        f'<polygon points="{_pts([pw, ps, bs, bw])}" fill="{left}" stroke="{stroke}" stroke-width="0.4"/>',
        f'<polygon points="{_pts([ps, pe, be, bs])}" fill="{right}" stroke="{stroke}" stroke-width="0.4"/>',
        f'<polygon points="{_pts([pn, pe, ps, pw])}" fill="{top}" stroke="{stroke}" stroke-width="0.4"/>',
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
    """Render a modern tower with a clean 45-degree slanted roofline."""
    m = (1.0 - size) / 2.0
    w0, w1 = week + m, week + 1.0 - m
    d0, d1 = day + m, day + 1.0 - m
    pn, pe = iso_project(w0, d0, base_z + high_h), iso_project(w1, d0, base_z + high_h)
    ps, pw = iso_project(w1, d1, base_z + low_h), iso_project(w0, d1, base_z + low_h)
    be, bs, bw = iso_project(w1, d0, base_z), iso_project(w1, d1, base_z), iso_project(w0, d1, base_z)
    return [
        f'<polygon points="{_pts([pw, ps, bs, bw])}" fill="{left}" stroke="#121721" stroke-width="0.4"/>',
        f'<polygon points="{_pts([ps, pe, be, bs])}" fill="{right}" stroke="#121721" stroke-width="0.4"/>',
        f'<polygon points="{_pts([pn, pe, ps, pw])}" fill="{roof}" stroke="#121721" stroke-width="0.45"/>',
    ]


def _parapet(week: float, day: float, size: float, roof_z: float, deck: str = "#363c46") -> list[str]:
    """Render a recessed dark roof deck inside a raised parapet rim."""
    m = (1.0 - size * 0.76) / 2.0
    w0, w1, d0, d1 = week + m, week + 1.0 - m, day + m, day + 1.0 - m
    pts = [
        iso_project(w0, d0, roof_z),
        iso_project(w1, d0, roof_z),
        iso_project(w1, d1, roof_z),
        iso_project(w0, d1, roof_z),
    ]
    return [f'<polygon points="{_pts(pts)}" fill="{deck}" stroke="#1d222b" stroke-width="0.35"/>']


def _hvac(week: float, day: float, size: float, roof_z: float) -> list[str]:
    """Render realistic rooftop mechanical penthouse and HVAC chiller."""
    return (
        _box(week, day, size * 0.36, roof_z, 3.6, "#7b828c", "#585e68", "#9ba2ad", ow=-0.08, od=-0.06)
        + _box(week, day, size * 0.18, roof_z, 2.2, "#9299a3", "#6b717a", "#b4bac4", ow=0.14, od=0.12)
    )


def _windows(
    week: float,
    day: float,
    size: float,
    base_z: float,
    height: float,
    seed_key: str,
    glass_sun: str,
    glass_shade: str,
    warm_lit: str = "#ffd98a",
    cool_lit: str = "#b8e6ff",
    cols: int = 3,
    band_mode: bool = False,
) -> list[str]:
    """Render realistic architectural windows with warm twilight interior glow."""
    step = 4.6 if band_mode else 5.2
    floors = max(1, int((height - 4.0) // step))
    m = (1.0 - size) / 2.0
    w0, w1, d0, d1 = week + m, week + 1.0 - m, day + m, day + 1.0 - m
    out: list[str] = []

    for f in range(floors):
        z0 = base_z + 2.8 + f * step
        z1 = z0 + (2.3 if band_mode else 2.6)
        if z1 >= base_z + height - 1.8:
            break

        if band_mode:
            lw0, lw1 = w0 + (w1 - w0) * 0.06, w0 + (w1 - w0) * 0.94
            rd0, rd1 = d0 + (d1 - d0) * 0.06, d0 + (d1 - d0) * 0.94
            rl = _seed(f"{seed_key}-bL-{f}")
            rr = _seed(f"{seed_key}-bR-{f}")
            lf = warm_lit if rl > 0.68 else (cool_lit if rl > 0.56 else glass_sun)
            rf = warm_lit if rr > 0.72 else (cool_lit if rr > 0.60 else glass_shade)
            cls_l = ' class="twinkle"' if rl > 0.88 else ""
            pts_l = [iso_project(lw0, d1, z1), iso_project(lw1, d1, z1), iso_project(lw1, d1, z0), iso_project(lw0, d1, z0)]
            pts_r = [iso_project(w1, rd0, z1), iso_project(w1, rd1, z1), iso_project(w1, rd1, z0), iso_project(w1, rd0, z0)]
            out.append(f'<polygon points="{_pts(pts_l)}" fill="{lf}" opacity="0.9"{cls_l}/>')
            out.append(f'<polygon points="{_pts(pts_r)}" fill="{rf}" opacity="0.84"/>')
            continue

        for c in range(cols):
            t0, t1 = (c + 0.18) / cols, (c + 0.82) / cols
            lw0, lw1 = w0 + (w1 - w0) * t0, w0 + (w1 - w0) * t1
            rd0, rd1 = d0 + (d1 - d0) * t0, d0 + (d1 - d0) * t1
            rl = _seed(f"{seed_key}-L-{f}-{c}")
            rr = _seed(f"{seed_key}-R-{f}-{c}")
            lf = warm_lit if rl > 0.54 else (cool_lit if rl > 0.44 else glass_sun)
            rf = warm_lit if rr > 0.58 else (cool_lit if rr > 0.48 else glass_shade)
            cls_l = ' class="twinkle"' if rl > 0.86 else ""
            pts_l = [iso_project(lw0, d1, z1), iso_project(lw1, d1, z1), iso_project(lw1, d1, z0), iso_project(lw0, d1, z0)]
            pts_r = [iso_project(w1, rd0, z1), iso_project(w1, rd1, z1), iso_project(w1, rd1, z0), iso_project(w1, rd0, z0)]
            out.append(f'<polygon points="{_pts(pts_l)}" fill="{lf}" opacity="0.92"{cls_l}/>')
            out.append(f'<polygon points="{_pts(pts_r)}" fill="{rf}" opacity="0.84"/>')

    return out


def _render_building(week: int, day: int, entry: ContributionDay, max_count: int) -> list[str]:
    """Render one realistic twilight landmark scaled by daily commits."""
    tier = classify_tier(entry.count, max_count)
    if tier == "park":
        roll = _seed(f"{entry.date}-park")
        if roll > 0.80:
            plaza = _box(week, day, 0.88, 0.0, 1.2, "#59606b", "#414752", "#6c7480", stroke="#1c222d")
            plaza.extend(_box(week, day, 0.46, 1.2, 0.5, "#1f6f8b", "#155166", "#38a3bd", stroke="none"))
            return plaza
        lot = _box(week, day, 0.88, 0.0, 1.5, "#2b5239", "#1e3b29", "#396e4b", stroke="#171f29")
        if roll > 0.28:
            t1x, t1y = iso_project(week + 0.36, day + 0.42, 3.2)
            t2x, t2y = iso_project(week + 0.62, day + 0.56, 3.8)
            lot.append(f'<circle cx="{t1x}" cy="{t1y}" r="2.6" fill="#234730"/>')
            lot.append(f'<circle cx="{t2x}" cy="{t2y}" r="2.2" fill="#4aa366"/>')
        return lot

    norm = math.sqrt(entry.count / max(max_count, 1))
    opts = ARCHETYPES_BY_TIER[tier]
    arch = opts[int(_seed(f"arch-{entry.date}") * len(opts)) % len(opts)]
    el: list[str] = []

    if arch == "nyc_brownstone":
        h = 14.0 + norm * 14.0
        el += _box(week, day, 0.82, 0.0, h, "#964d3e", "#6b3429", "#ad6657")
        el += _parapet(week, day, 0.82, h, "#423a38")
        el += _windows(week, day, 0.82, 0.0, h, entry.date, "#252a33", "#191d24", "#ffda85", "#ffecc2", cols=3)
        el += _box(week, day, 0.24, h, 4.6, "#856247", "#5e4431", "#9e785a", ow=-0.12, od=-0.10)
        return el

    if arch == "paris_haussmann":
        h = 13.0 + norm * 13.0
        el += _box(week, day, 0.84, 0.0, h, "#c7bfb2", "#9c9487", "#dbd4c8")
        el += _windows(week, day, 0.84, 0.0, h, entry.date, "#2b3645", "#1d2530", "#ffe094", "#fff0c4", cols=3)
        el += _box(week, day, 0.76, h, 4.8, "#455163", "#2f3847", "#59677d")
        el += _parapet(week, day, 0.76, h + 4.8, "#35404f")
        return el

    if arch == "miami_stucco":
        h = 14.0 + norm * 16.0
        el += _box(week, day, 0.82, 0.0, h, "#dcd7cc", "#b3aea3", "#ede9e0")
        el += _windows(week, day, 0.82, 0.0, h, entry.date, "#3f7685", "#29525e", "#ffe3a3", "#8ef2eb", band_mode=True)
        el += _parapet(week, day, 0.82, h, "#636d78")
        el += _box(week, day, 0.36, h, 0.8, "#29a8bd", "#1c7b8c", "#52d4e8", stroke="none")
        return el

    if arch == "chicago_bronze":
        h = 26.0 + norm * 30.0
        el += _box(week, day, 0.82, 0.0, h, "#635142", "#42352b", "#7a6655")
        el += _windows(week, day, 0.82, 0.0, h, entry.date, "#2b241e", "#1c1713", "#ffd87d", "#f5e3b8", cols=3)
        el += _parapet(week, day, 0.82, h, "#38332f")
        el += _hvac(week, day, 0.82, h)
        return el

    if arch == "miami_condo":
        h = 28.0 + norm * 32.0
        el += _box(week, day, 0.80, 0.0, h, "#d1cfc7", "#a8a69e", "#e6e4dc")
        el += _windows(week, day, 0.80, 0.0, h, entry.date, "#3d7a8c", "#275463", "#ffe199", "#8cebf5", band_mode=True)
        for z in range(6, int(h) - 2, 7):
            el += _box(week, day, 0.85, float(z), 1.1, "#e8e6de", "#c2bfb6", "#f5f3ec", stroke="#78766f")
        el += _parapet(week, day, 0.80, h, "#5e6770")
        el += _box(week, day, 0.36, h, 0.9, "#2eb3c9", "#1f8496", "#64dcf0", stroke="none")
        return el

    if arch == "midtown_limestone":
        h = 26.0 + norm * 30.0
        el += _box(week, day, 0.84, 0.0, h, "#bfb7a8", "#948c7e", "#d4cdc0")
        el += _windows(week, day, 0.84, 0.0, h, entry.date, "#2b3745", "#1c242e", "#ffd980", "#d4ecff", cols=3)
        el += _parapet(week, day, 0.84, h, "#4a4844")
        el += _hvac(week, day, 0.84, h)
        return el

    if arch == "glass_curtain":
        h = 44.0 + norm * 36.0
        el += _box(week, day, 0.82, 0.0, h, "#5e7f96", "#3d586b", "#7ea1b8")
        el += _windows(week, day, 0.82, 0.0, h, entry.date, "#344e63", "#223647", "#ffdc8a", "#9ce3ff", band_mode=True)
        el += _parapet(week, day, 0.82, h, "#343d47")
        el += _hvac(week, day, 0.82, h)
        return el

    if arch == "rockefeller_deco":
        h1, h2 = 30.0 + norm * 24.0, 22.0 + norm * 18.0
        el += _box(week, day, 0.86, 0.0, h1, "#c4bcb0", "#999184", "#d9d2c5")
        el += _windows(week, day, 0.86, 0.0, h1, entry.date, "#2c3847", "#1e2733", "#ffdc85", "#d4ecff", cols=3)
        el += _parapet(week, day, 0.86, h1, "#54504b")
        el += _box(week, day, 0.62, h1, h2, "#cfc8bc", "#a39c90", "#e3ddd1")
        el += _windows(week, day, 0.62, h1, h2, f"{entry.date}-r2", "#2c3847", "#1e2733", "#ffdc85", "#b8e6ff", cols=2)
        el += _parapet(week, day, 0.62, h1 + h2, "#4a4844")
        el += _hvac(week, day, 0.62, h1 + h2)
        return el

    if arch == "singapore_terrace":
        h1, h2 = 24.0 + norm * 20.0, 24.0 + norm * 20.0
        el += _box(week, day, 0.84, 0.0, h1, "#82929e", "#5b6975", "#9fb0bd")
        el += _windows(week, day, 0.84, 0.0, h1, entry.date, "#354d5e", "#223442", "#ffe094", "#9ef0db", band_mode=True)
        el += _box(week, day, 0.86, h1, 4.2, "#35784c", "#235435", "#4ca86a")
        el += _box(week, day, 0.68, h1 + 4.2, h2, "#92a3b0", "#697985", "#b0c1cf")
        el += _windows(week, day, 0.68, h1 + 4.2, h2, f"{entry.date}-s2", "#354d5e", "#223442", "#ffe094", "#9ef0db", band_mode=True)
        el += _parapet(week, day, 0.68, h1 + 4.2 + h2, "#3b754e")
        return el

    if arch == "citigroup_slant":
        low_h = 44.0 + norm * 30.0
        el += _slanted(week, day, 0.82, 0.0, low_h, low_h + 15.0, "#bcc4cc", "#8e97a3", "#d9e0e8")
        el += _windows(week, day, 0.82, 0.0, low_h - 2.0, entry.date, "#3b4c5e", "#273442", "#ffdd8a", "#a8e4ff", band_mode=True)
        return el

    if arch == "willis_tower":
        t1, t2, t3 = 46.0 + norm * 34.0, 26.0 + norm * 20.0, 16.0 + norm * 12.0
        el += _box(week, day, 0.88, 0.0, t1, "#333942", "#20242b", "#464d59")
        el += _windows(week, day, 0.88, 0.0, t1, entry.date, "#1c2026", "#13161a", "#ffd97d", "#c7e5ff", band_mode=True)
        el += _box(week, day, 0.66, t1, t2, "#3b424d", "#262b33", "#505866", ow=-0.05)
        el += _windows(week, day, 0.66, t1, t2, f"{entry.date}-w2", "#1c2026", "#13161a", "#ffd97d", "#c7e5ff", band_mode=True)
        el += _box(week, day, 0.44, t1 + t2, t3, "#454d59", "#2e333d", "#5c6675", ow=-0.08)
        el += _parapet(week, day, 0.44, t1 + t2 + t3, "#2b3038")
        tx, ty = iso_project(week + 0.42, day + 0.5, t1 + t2 + t3 + 1.5)
        el.append(f'<circle class="crown-light" cx="{tx}" cy="{ty}" r="1.9" fill="#ff5c77" filter="url(#softGlow)"/>')
        return el

    if arch == "modern_glass_tower":
        t1, t2, t3 = 44.0 + norm * 32.0, 28.0 + norm * 22.0, 16.0 + norm * 12.0
        el += _box(week, day, 0.86, 0.0, t1, "#6c8b9e", "#496475", "#8caac0")
        el += _windows(week, day, 0.86, 0.0, t1, entry.date, "#395469", "#263b4d", "#ffe094", "#a8e8ff", band_mode=True)
        el += _box(week, day, 0.66, t1, t2, "#7c9cb0", "#567387", "#9cbcd1")
        el += _windows(week, day, 0.66, t1, t2, f"{entry.date}-m2", "#395469", "#263b4d", "#ffe094", "#a8e8ff", band_mode=True)
        el += _box(week, day, 0.48, t1 + t2, t3, "#92b1c4", "#688599", "#b5d1e3")
        el += _parapet(week, day, 0.48, t1 + t2 + t3, "#3f4f5c")
        el += _hvac(week, day, 0.48, t1 + t2 + t3)
        return el

    if arch == "champagne_supertall":
        t1, t2, t3 = 42.0 + norm * 32.0, 26.0 + norm * 20.0, 16.0 + norm * 12.0
        el += _box(week, day, 0.86, 0.0, t1, "#b09e84", "#85755f", "#c9b89f")
        el += _windows(week, day, 0.86, 0.0, t1, entry.date, "#4a4033", "#302920", "#ffe39c", "#fff0c7", band_mode=True)
        el += _box(week, day, 0.64, t1, t2, "#bdab91", "#918069", "#d6c6ad")
        el += _windows(week, day, 0.64, t1, t2, f"{entry.date}-c2", "#4a4033", "#302920", "#ffe39c", "#fff0c7", band_mode=True)
        el += _box(week, day, 0.44, t1 + t2, t3, "#ccbba1", "#9e8e77", "#e3d4bc")
        el += _parapet(week, day, 0.44, t1 + t2 + t3, "#5e5549")
        return el

    # Classic NYC Empire State limestone stepped Art Deco supertall (clean crown, no pointy spike)
    t1, t2, t3, t4 = 44.0 + norm * 32.0, 24.0 + norm * 18.0, 14.0 + norm * 12.0, 8.0 + norm * 6.0
    el += _box(week, day, 0.88, 0.0, t1, "#ccc3b4", "#a1988a", "#e0d8cb")
    el += _windows(week, day, 0.88, 0.0, t1, entry.date, "#303d4d", "#1f2936", "#ffdf8c", "#d6eeff", cols=3)
    el += _parapet(week, day, 0.88, t1, "#57534d")
    el += _box(week, day, 0.66, t1, t2, "#d6cec0", "#aba396", "#e8e1d5")
    el += _windows(week, day, 0.66, t1, t2, f"{entry.date}-e2", "#303d4d", "#1f2936", "#ffdf8c", "#d6eeff", cols=2)
    el += _box(week, day, 0.44, t1 + t2, t3, "#ded7cb", "#b3aca0", "#f0ebe1")
    el += _box(week, day, 0.26, t1 + t2 + t3, t4, "#bfc7d1", "#929ba6", "#dce3eb")
    tx, ty = iso_project(week + 0.5, day + 0.5, t1 + t2 + t3 + t4 + 1.2)
    el.append(f'<circle class="crown-light" cx="{tx}" cy="{ty}" r="2.0" fill="#ffd980" filter="url(#softGlow)"/>')
    return el


def build_skyline_svg(weeks: list[list[ContributionDay]], username: str) -> str:
    """Build the complete animated Blue-Hour Architectural Skyline SVG."""
    all_days = [d for w in weeks for d in w]
    total_commits = sum(d.count for d in all_days)
    active_towers = sum(1 for d in all_days if d.count > 0)
    max_count = max((d.count for d in all_days), default=1)
    num_weeks, num_days = max(len(weeks), 1), 7

    global ORIGIN_X, ORIGIN_Y
    ORIGIN_X = (1100.0 - (num_weeks + num_days) * (TILE_W / 2.0)) / 2.0 + num_days * (TILE_W / 2.0)
    ORIGIN_Y = 172.0

    pad, slab_depth = 0.65, 15.0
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

    w_pad = 1.7
    w_n, w_e, w_s, w_w = (
        iso_project(-w_pad, -w_pad, -slab_depth - 2),
        iso_project(num_weeks + w_pad, -w_pad, -slab_depth - 2),
        iso_project(num_weeks + w_pad, num_days + w_pad, -slab_depth - 2),
        iso_project(-w_pad, num_days + w_pad, -slab_depth - 2),
    )

    streets: list[str] = []
    for w in range(0, num_weeks + 1, 2):
        p1, p2 = iso_project(w, 0, 0.2), iso_project(w, num_days, 0.2)
        streets.append(f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" stroke="#757d8a" stroke-width="0.5" opacity="0.35"/>')
    for d in range(0, num_days + 1):
        p1, p2 = iso_project(0, d, 0.2), iso_project(num_weeks, d, 0.2)
        streets.append(f'<line x1="{p1[0]}" y1="{p1[1]}" x2="{p2[0]}" y2="{p2[1]}" stroke="#757d8a" stroke-width="0.5" opacity="0.35"/>')

    # Subtle golden-hour traffic streams along two main avenues
    t1_a, t1_b = iso_project(0, 2.0, 0.6), iso_project(num_weeks, 2.0, 0.6)
    t2_a, t2_b = iso_project(num_weeks, 5.0, 0.6), iso_project(0, 5.0, 0.6)

    buildings: list[str] = []
    for w_idx, week in enumerate(weeks):
        for d_idx, entry in enumerate(week):
            buildings.extend(_render_building(w_idx, d_idx, entry, max_count))

    stars = [
        f'<circle cx="{round(_seed(f"sx-{i}") * 1080 + 10, 1)}" cy="{round(_seed(f"sy-{i}") * 195 + 12, 1)}" '
        f'r="{round(0.6 + _seed(f"sr-{i}") * 1.0, 2)}" fill="#e2e8f0" opacity="{round(0.2 + _seed(f"so-{i}") * 0.45, 2)}"/>'
        for i in range(32)
    ]

    safe_user = escape(username)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 540" width="100%" height="540">
  <defs>
    <linearGradient id="twilightSky" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#09101d"/>
      <stop offset="52%" stop-color="#121e33"/>
      <stop offset="100%" stop-color="#1d2c42"/>
    </linearGradient>
    <radialGradient id="goldenHorizon" cx="35%" cy="42%" r="62%">
      <stop offset="0%" stop-color="#f5c98a" stop-opacity="0.14"/>
      <stop offset="50%" stop-color="#5698bd" stop-opacity="0.08"/>
      <stop offset="100%" stop-color="#09101d" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="frameAccent" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#00e5ff" stop-opacity="0.55"/>
      <stop offset="50%" stop-color="#ffd98a" stop-opacity="0.5"/>
      <stop offset="100%" stop-color="#00ffa3" stop-opacity="0.55"/>
    </linearGradient>
    <filter id="softGlow" x="-80%" y="-80%" width="260%" height="260%">
      <feGaussianBlur stdDeviation="2.2" result="blur"/>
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
    .sans {{
      font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, Helvetica, Arial, sans-serif;
    }}
    .island-float {{
      animation: floatCity 7s ease-in-out infinite;
    }}
    .water-shimmer {{
      animation: shimmer 5.5s ease-in-out infinite alternate;
    }}
    .twinkle {{
      animation: winTwinkle 4.2s ease-in-out infinite alternate;
    }}
    .crown-light {{
      animation: crownPulse 2.4s ease-in-out infinite;
    }}
    .traffic-fwd {{
      animation: flowA 5.5s linear infinite;
    }}
    .traffic-rev {{
      animation: flowB 6.8s linear infinite;
    }}
    @keyframes floatCity {{
      0%, 100% {{ transform: translateY(0px); }}
      50% {{ transform: translateY(-5px); }}
    }}
    @keyframes shimmer {{
      0% {{ opacity: 0.36; }}
      100% {{ opacity: 0.65; }}
    }}
    @keyframes winTwinkle {{
      0% {{ opacity: 0.94; }}
      100% {{ opacity: 0.42; }}
    }}
    @keyframes crownPulse {{
      0%, 100% {{ opacity: 0.95; }}
      50% {{ opacity: 0.25; }}
    }}
    @keyframes flowA {{
      from {{ stroke-dashoffset: 96; }}
      to {{ stroke-dashoffset: 0; }}
    }}
    @keyframes flowB {{
      from {{ stroke-dashoffset: 0; }}
      to {{ stroke-dashoffset: 96; }}
    }}
  </style>

  <g clip-path="url(#frameClip)">
    <rect x="0" y="0" width="1100" height="540" fill="url(#twilightSky)"/>
    <rect x="0" y="0" width="1100" height="540" fill="url(#goldenHorizon)"/>
    <g>{"".join(stars)}</g>

    <g class="island-float">
      <!-- Shimmering River Water Halo -->
      <polygon class="water-shimmer" points="{_pts([w_n, w_e, w_s, w_w])}" fill="#234866" fill-opacity="0.55" stroke="#4ea3cc" stroke-width="0.9" stroke-opacity="0.5"/>

      <!-- Granite & Asphalt City Island Plinth -->
      <polygon points="{_pts([i_w, i_s, b_s, b_w])}" fill="#3d4452" stroke="#1e2430" stroke-width="0.8"/>
      <polygon points="{_pts([i_s, i_e, b_e, b_s])}" fill="#282d38" stroke="#1e2430" stroke-width="0.8"/>
      <polygon points="{_pts([i_n, i_e, i_s, i_w])}" fill="#2f3542" stroke="#4b5363" stroke-width="0.9"/>

      <!-- Streets & Moving Golden Traffic Light Trails -->
      <g>{"".join(streets)}</g>
      <line class="traffic-fwd" x1="{t1_a[0]}" y1="{t1_a[1]}" x2="{t1_b[0]}" y2="{t1_b[1]}" stroke="#ffd980" stroke-width="1.5" stroke-dasharray="10 86" stroke-linecap="round" opacity="0.72"/>
      <line class="traffic-rev" x1="{t2_a[0]}" y1="{t2_a[1]}" x2="{t2_b[0]}" y2="{t2_b[1]}" stroke="#9ce3ff" stroke-width="1.3" stroke-dasharray="8 88" stroke-linecap="round" opacity="0.58"/>

      <!-- Detailed Realistic Twilight Landmarks -->
      <g>{"".join(buildings)}</g>
    </g>

    <!-- Sleek Architectural HUD Plaque -->
    <g transform="translate(24, 22)">
      <rect x="0" y="0" width="464" height="62" rx="8" fill="#0b1220" fill-opacity="0.84" stroke="#2c3e59" stroke-width="1"/>
      <circle class="crown-light" cx="18" cy="22" r="3.8" fill="#00ffa3"/>
      <text x="30" y="26" class="sans" font-size="13" font-weight="700" fill="#e6edf3" letter-spacing="1.2">CONTRIBUTION METROPOLIS // BLUE HOUR</text>
      <text x="16" y="47" class="mono" font-size="11" fill="#94a3b8">@{safe_user}  |  <tspan fill="#ffd980">{total_commits}</tspan> COMMITS  |  <tspan fill="#7dd3fc">{active_towers}</tspan> BUILDINGS  |  PEAK <tspan fill="#00ffa3">{max_count}</tspan>/DAY</text>
    </g>

    <!-- Material Legend -->
    <g transform="translate(690, 492)">
      <rect x="0" y="0" width="386" height="28" rx="6" fill="#0b1220" fill-opacity="0.84" stroke="#2c3e59" stroke-width="1"/>
      <rect x="12" y="9" width="10" height="10" rx="2" fill="#964d3e"/>
      <text x="27" y="18" class="mono" font-size="9.5" fill="#cbd5e1">BRICK</text>
      <rect x="72" y="9" width="10" height="10" rx="2" fill="#d6cec0"/>
      <text x="87" y="18" class="mono" font-size="9.5" fill="#cbd5e1">LIMESTONE</text>
      <rect x="158" y="9" width="10" height="10" rx="2" fill="#6c8b9e"/>
      <text x="173" y="18" class="mono" font-size="9.5" fill="#cbd5e1">GLASS</text>
      <rect x="220" y="9" width="10" height="10" rx="2" fill="#635142"/>
      <text x="235" y="18" class="mono" font-size="9.5" fill="#cbd5e1">BRONZE</text>
      <rect x="288" y="9" width="10" height="10" rx="2" fill="#396e4b"/>
      <text x="303" y="18" class="mono" font-size="9.5" fill="#cbd5e1">PARK</text>
    </g>
  </g>

  <rect x="2" y="2" width="1096" height="536" rx="14" fill="none" stroke="url(#frameAccent)" stroke-width="1.2"/>
</svg>
"""


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for generating the Blue-Hour Architectural Skyline SVG."""
    parser = argparse.ArgumentParser(description="Generate Blue-Hour 3D Contribution Skyline SVG.")
    parser.add_argument("--username", required=True, help="GitHub username")
    parser.add_argument("--output", default="assets/manhattan-skyline.svg", help="Output SVG path")
    args = parser.parse_args(argv)

    weeks = fetch_contributions(args.username, token=os.getenv("GITHUB_TOKEN"))
    svg = build_skyline_svg(weeks, username=args.username)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        handle.write(svg)
    print(f"Generated skyline at {args.output} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
