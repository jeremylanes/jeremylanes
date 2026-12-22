"""Unit tests for the Manhattan 3D isometric contribution skyline generator.

Usage example::

    python3 -m unittest discover -s tests -v
"""

import unittest
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from bin.generate_manhattan_skyline import (
    ContributionDay,
    build_skyline_svg,
    classify_building_tier,
    iso_project,
    parse_contributions_html,
    select_building_archetype,
)


class TestManhattanSkyline(unittest.TestCase):
    """Test suite verifying projection, tier classification, parsing, and SVG output."""

    def test_iso_project_origin_and_axes(self):
        """Verify isometric projection maps grid coordinates consistently."""
        x0, y0 = iso_project(0, 0, 0)
        x_week, y_week = iso_project(1, 0, 0)
        x_day, y_day = iso_project(0, 1, 0)
        x_up, y_up = iso_project(0, 0, 20)

        self.assertGreater(x_week, x0)
        self.assertGreater(y_week, y0)
        self.assertLess(x_day, x0)
        self.assertGreater(y_day, y0)
        self.assertEqual(x_up, x0)
        self.assertLess(y_up, y0)

    def test_classify_building_tier(self):
        """Verify commit counts map to expected Manhattan architectural tiers."""
        self.assertEqual(classify_building_tier(0, 15), "park")
        self.assertEqual(classify_building_tier(1, 15), "brownstone")
        self.assertEqual(classify_building_tier(4, 15), "midrise")
        self.assertEqual(classify_building_tier(8, 15), "highrise")
        self.assertEqual(classify_building_tier(15, 15), "supertall")

    def test_parse_contributions_html(self):
        """Verify public GitHub contributions HTML snippet is parsed accurately."""
        sample_html = (
            '<td data-date="2026-01-01" data-level="0" id="contribution-day-component-0-0">'
            '</td><tool-tip for="contribution-day-component-0-0">No contributions on January 1st.</tool-tip>'
            '<td data-date="2026-01-02" data-level="3" id="contribution-day-component-1-0">'
            '</td><tool-tip for="contribution-day-component-1-0">12 contributions on January 2nd.</tool-tip>'
        )
        days = parse_contributions_html(sample_html)
        self.assertEqual(len(days), 2)
        self.assertEqual(days[0].date, "2026-01-01")
        self.assertEqual(days[0].count, 0)
        self.assertEqual(days[1].date, "2026-01-02")
        self.assertEqual(days[1].count, 12)

    def test_select_building_archetype_provides_world_diversity(self):
        """Verify each tier deterministically selects diverse global architectural styles."""
        low_styles = {select_building_archetype("brownstone", f"2026-01-{d:02d}") for d in range(1, 25)}
        mid_styles = {select_building_archetype("midrise", f"2026-02-{d:02d}") for d in range(1, 25)}
        high_styles = {select_building_archetype("highrise", f"2026-03-{d:02d}") for d in range(1, 25)}
        super_styles = {select_building_archetype("supertall", f"2026-04-{d:02d}") for d in range(1, 25)}

        self.assertGreaterEqual(len(low_styles), 3)
        self.assertGreaterEqual(len(mid_styles), 3)
        self.assertGreaterEqual(len(high_styles), 3)
        self.assertGreaterEqual(len(super_styles), 3)

    def test_build_skyline_svg_is_valid_xml_with_buildings_and_beacons(self):
        """Verify generated SVG is valid XML and includes buildings, windows, and beacons."""
        start = date(2026, 1, 4)
        weeks = []
        for w in range(10):
            week = []
            for d in range(7):
                day_date = (start + timedelta(days=w * 7 + d)).isoformat()
                count = (w * 2 + d) % 14 if (w + d) % 2 == 0 else 0
                week.append(ContributionDay(date=day_date, count=count, weekday=d))
            weeks.append(week)

        svg = build_skyline_svg(weeks, username="jeremylanes")
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertIn("WORLD CONTRIBUTION SKYLINE", svg)
        self.assertIn("jeremylanes", svg)
        self.assertIn("beacon", svg)
        self.assertIn("searchlight", svg)
        self.assertIn("sky-cruiser", svg)

    def test_build_skyline_svg_blocks_style(self):
        """Verify classic 3D blocks render style produces valid animated XML."""
        start = date(2026, 1, 4)
        weeks = [
            [
                ContributionDay(
                    date=(start + timedelta(days=w * 7 + d)).isoformat(),
                    count=(w + d) % 8,
                    weekday=d,
                )
                for d in range(7)
            ]
            for w in range(6)
        ]

        svg = build_skyline_svg(weeks, username="jeremylanes", style="blocks")
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertIn("3D CONTRIBUTION BLOCKS", svg)
        self.assertIn("jeremylanes", svg)


if __name__ == "__main__":
    unittest.main()
