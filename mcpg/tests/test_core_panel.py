"""Тесты core panel для save_chart (issue #37, PR-2)."""
from __future__ import annotations

import unittest

from mcpg.charts.core_panel import ChartError, core_panel, core_version


class CorePanelTests(unittest.TestCase):
    def test_timeseries_options_and_unit(self):
        panel, dropped = core_panel({
            "type": "barchart", "unit": "bytes", "title": "HTTP",
            "options": {"stacking": "normal", "legend.showLegend": False},
        })
        self.assertEqual(panel["type"], "barchart")
        self.assertEqual(panel["pluginVersion"], core_version())
        self.assertEqual(panel["options"]["stacking"], "normal")
        self.assertFalse(panel["options"]["legend"]["showLegend"])
        self.assertEqual(panel["fieldConfig"]["defaults"]["unit"], "bytes")
        self.assertEqual(panel["title"], "HTTP")
        self.assertEqual(panel["fieldConfig"]["overrides"], [])
        self.assertEqual(dropped, [])

    def test_defaults_applied_when_not_set(self):
        panel, _ = core_panel({"type": "timeseries"})
        self.assertEqual(panel["options"]["legend"]["showLegend"], True)

    def test_unknown_path_dropped(self):
        panel, dropped = core_panel({"type": "barchart",
                                     "options": {"notAnOption": 1}})
        self.assertIn("options.notAnOption", dropped)
        self.assertNotIn("notAnOption", panel["options"])

    def test_field_override(self):
        panel, dropped = core_panel({
            "type": "timeseries",
            "fieldConfig": {"overrides": [{
                "matcher": {"id": "byName", "options": "x"},
                "properties": [{"id": "unit", "value": "percent"},
                               {"id": "bogus", "value": 1}],
            }]},
        })
        props = panel["fieldConfig"]["overrides"][0]["properties"]
        self.assertEqual(props, [{"id": "unit", "value": "percent"}])
        self.assertIn("fieldConfig.overrides.bogus", dropped)

    def test_no_core_panel(self):
        with self.assertRaises(ChartError):
            core_panel({"type": "boxplot"})
        with self.assertRaises(ChartError):
            core_panel({"type": "nope"})
        with self.assertRaises(ChartError):
            core_panel({})


if __name__ == "__main__":
    unittest.main()
