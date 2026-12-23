"""Тесты get_chart_options (issue #11): текст опций из снимка viz-contract."""
from __future__ import annotations

import json
import unittest

from mcpg.core.errors import McpgError
from mcpg.tools.registry import default_registry

DOMAIN = "rendering"


def tool_name(handler: str) -> str:
    for t in default_registry().all():
        if t.contract.module == DOMAIN and t.contract.go_handler == handler:
            return t.name
    raise AssertionError(handler)


def call(args: dict) -> dict:
    result = default_registry().call(tool_name("getChartOptions"), args, object())
    assert result["isError"] is False, result
    return result


class ChartOptionsTests(unittest.TestCase):
    def test_known_chart_text(self):
        out = call({"type": "timeseries"})
        text = out["content"][0]["text"]
        self.assertTrue(text.startswith("Options of timeseries."))
        self.assertIn("Field options of timeseries.", text)
        self.assertIn("An override is", text)

    def test_advanced_lists_more(self):
        base = call({"type": "timeseries"})["content"][0]["text"]
        adv = call({"type": "timeseries", "advanced": True})["content"][0]["text"]
        self.assertGreaterEqual(len(adv.splitlines()), len(base.splitlines()))

    def test_unknown_chart_error(self):
        with self.assertRaises(McpgError) as exc:
            call({"type": "no-such-chart"})
        self.assertIn("is not a chart", str(exc.exception))
        self.assertIn("timeseries", str(exc.exception))


if __name__ == "__main__":
    unittest.main()
