import unittest

from mcpg.tools.pyroscope import _table_from_flamebearer

HEADER = "# Profile (flat / cumulative / function)"


def _data(levels, names=None):
    if names is None:
        names = ["root", "foo", "bar"]
    return {"flamebearer": {"names": names, "levels": levels}}


class TableFromFlamebearerTest(unittest.TestCase):
    def test_aggregates_flat_and_cum(self):
        data = _data([
            [0, 50, 20, 0, 50, 30, 30, 1],
            [50, 80, 80, 1],
        ])
        out = _table_from_flamebearer(data, 10)
        lines = out.splitlines()
        self.assertEqual(lines[0], HEADER)
        self.assertIn("110\t80\tfoo", lines)
        self.assertIn("20\t50\troot", lines)

    def test_order_and_max_nodes(self):
        data = _data([[0, 100, 10, 0, 10, 60, 60, 1, 70, 30, 30, 2]])
        out = _table_from_flamebearer(data, 2)
        lines = out.splitlines()
        self.assertEqual(lines[0], HEADER)
        body = lines[1:]
        self.assertEqual(len(body), 2)
        self.assertEqual(body[0], "60\t60\tfoo")
        self.assertEqual(body[1], "30\t30\tbar")

    def test_empty_levels_header_only(self):
        data = _data([])
        out = _table_from_flamebearer(data, 10)
        lines = out.splitlines()
        self.assertEqual(lines[0], HEADER)
        self.assertEqual(len(lines), 1)


if __name__ == "__main__":
    unittest.main()
