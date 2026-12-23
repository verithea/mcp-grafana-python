"""Тесты _interpolate (Умману, ревью Дедала) — issue #11."""
from __future__ import annotations

import unittest

from mcpg.tools.run_panel_query import _interpolate


class TestInterpolate(unittest.TestCase):
    def test_single_forms(self):
        variables = {"name": "world", "count": "42"}
        self.assertEqual(_interpolate("hi $name", variables), "hi world")
        self.assertEqual(_interpolate("n=${name}, c=${count}", variables),
                         "n=world, c=42")
        self.assertEqual(_interpolate("x=[[name]]", variables), "x=world")
        self.assertEqual(_interpolate("v=${count:03d}", variables), "v=42")

    def test_nested_list_and_dict(self):
        variables = {"a": "1", "b": "two"}
        value = {"k1": "$a", "k2": ["${b}", {"deep": "[[a]]-$b"}]}
        self.assertEqual(_interpolate(value, variables),
                         {"k1": "1", "k2": ["two", {"deep": "1-two"}]})

    def test_unknown_variable_untouched(self):
        variables = {"known": "yes"}
        self.assertEqual(
            _interpolate("$unknown and ${missing} and [[nope]]", variables),
            "$unknown and ${missing} and [[nope]]")
        self.assertEqual(_interpolate("$known/$missing", variables),
                         "yes/$missing")

    def test_non_string_passthrough(self):
        variables = {"a": "1"}
        self.assertEqual(_interpolate(42, variables), 42)
        self.assertEqual(_interpolate(3.14, variables), 3.14)
        self.assertIsNone(_interpolate(None, variables))
        self.assertEqual(_interpolate(True, variables), True)


if __name__ == "__main__":
    unittest.main()
