"""Тесты порта индекса/поиска grafanadocs (D-4, #45)."""
from __future__ import annotations

import unittest

from mcpg.tools import _grafanadocs_index as gi

INDEX = """\ufeff## Grafana Agent documentation
- [Clustering](https://grafana.com/docs/agent/clustering.md): Learn about clustering
- [Flow](https://grafana.com/docs/agent/flow.md): Flow mode
- [Profile](https://grafana.com/docs/agent/profile.md): Profiles and settings
- [File](https://grafana.com/docs/agent/file.md): File configuration
- [Bad](https://evil.example/docs/bad.md): must be skipped
- [Second](https://grafana.com/docs/agent/second.md): Second page
## Documentation home
- [Home](https://grafana.com/docs.md): skip product
## Copyright notice
- [Copy](https://grafana.com/docs/copyright.md): skip product
"""


def _index(entries: str) -> gi.Index:
    return gi.parse_index("## Test documentation\n" + entries)


class IndexParseTests(unittest.TestCase):
    def test_products_and_entries(self) -> None:
        idx = gi.parse_index(INDEX)
        self.assertEqual([(p.name, p.count) for p in idx.products],
                         [("Grafana Agent", 5)])
        self.assertEqual(len(idx.entries), 5)
        first = idx.entries[0]
        self.assertEqual(first, gi.Entry(
            title="Clustering",
            url="https://grafana.com/docs/agent/clustering.md",
            description="Learn about clustering",
            product="Grafana Agent",
        ))
        self.assertNotIn("Documentation home", [p.name for p in idx.products])
        self.assertNotIn("Copyright notice", [p.name for p in idx.products])

    def test_products_counts_sum_entries(self) -> None:
        idx = gi.parse_index(INDEX)
        self.assertEqual(sum(p.count for p in idx.products), len(idx.entries))

    def test_entry_before_first_product_is_dropped(self) -> None:
        idx = gi.parse_index(
            "- [Orphan](https://grafana.com/docs/orphan.md): no product\n"
            "## Grafana Tempo documentation\n"
            "- [Real](https://grafana.com/docs/tempo.md): has a product\n")
        self.assertEqual([e.title for e in idx.entries], ["Real"])
        self.assertEqual(idx.entries[0].product, "Grafana Tempo")

    def test_garbage_and_empty(self) -> None:
        self.assertEqual(gi.parse_index("").entries, [])
        self.assertEqual(gi.parse_index("").products, [])
        self.assertEqual(gi.parse_index("not an index\n\n- broken\n").entries, [])

    def test_product_count_zero_allowed(self) -> None:
        idx = gi.parse_index("## Empty Product\n## Next Product\n"
                             "- [X](https://grafana.com/docs/x.md): x\n")
        self.assertEqual([(p.name, p.count) for p in idx.products],
                         [("Empty Product", 0), ("Next Product", 1)])


class IndexSearchTests(unittest.TestCase):
    def test_search_title_first(self) -> None:
        idx = _index(
            "- [Clustering](https://grafana.com/docs/c.md): overview\n"
            "- [Concept](https://grafana.com/docs/d.md): clustering concept\n")
        results = gi.search(idx, "clustering")
        self.assertTrue(results)
        self.assertEqual(results[0].title, "Clustering")
        self.assertEqual([r.title for r in results], ["Clustering", "Concept"])

    def test_word_boundary(self) -> None:
        idx = _index(
            "- [Profile](https://grafana.com/docs/p.md): Profiles and settings\n"
            "- [File](https://grafana.com/docs/f.md): File configuration\n")
        self.assertEqual([e.title for e in gi.search(idx, "file")], ["File"])

    def test_product_filter_resolution(self) -> None:
        idx = gi.parse_index(
            "## Grafana Agent documentation\n"
            "- [Clustering](https://grafana.com/docs/a.md): clustering\n"
            "## Grafana Tempo documentation\n"
            "- [Clustering](https://grafana.com/docs/t.md): clustering\n")
        self.assertEqual({e.product for e in gi.search(
            idx, "clustering", product="grafana agent")}, {"Grafana Agent"})
        self.assertEqual({e.product for e in gi.search(
            idx, "clustering", product="grafana")}, {"Grafana Agent", "Grafana Tempo"})
        self.assertEqual({e.product for e in gi.search(
            idx, "clustering", product="tempo")}, {"Grafana Tempo"})
        self.assertEqual(gi.search(idx, "clustering", product="nonexistent"), [])

    def test_empty_query(self) -> None:
        idx = gi.parse_index(INDEX)
        self.assertEqual(gi.search(idx, ""), [])
        self.assertEqual(gi.search(idx, "a b"), [])

    def test_default_and_custom_limit(self) -> None:
        idx = _index("".join(
            f"- [Clustering {i}](https://grafana.com/docs/c{i}.md): clustering\n"
            for i in range(7)))
        self.assertEqual(len(gi.search(idx, "clustering")), 5)
        self.assertEqual(len(gi.search(idx, "clustering", limit=3)), 3)

    def test_all_tokens_bonus(self) -> None:
        idx = _index(
            "- [Grafana Agent Flow](https://grafana.com/docs/f.md): "
            "Grafana Agent Flow mode\n"
            "- [Grafana Agent](https://grafana.com/docs/a.md): Grafana Agent overview\n"
            "- [Agent](https://grafana.com/docs/x.md): Agent only\n")
        results = gi.search(idx, "grafana agent flow")
        self.assertEqual(results[0].title, "Grafana Agent Flow")

    def test_tokenize_and_word_set(self) -> None:
        self.assertEqual(gi.tokenize("PromQL query"), ["promql", "query"])
        self.assertEqual(gi.tokenize("a b"), [])
        self.assertEqual(gi.tokenize("k6-browser"), ["k6", "browser"])
        words = gi.word_set("Grafana Agent Flow")
        self.assertTrue({"grafana", "agent", "flow"} <= words)
        self.assertNotIn("graf", words)

    def test_build_idf(self) -> None:
        self.assertEqual(gi.build_idf([]), {})
        idx = _index(
            "- [Common](https://grafana.com/docs/a.md): common term\n"
            "- [Common two](https://grafana.com/docs/b.md): common\n"
            "- [Rare](https://grafana.com/docs/c.md): rare term\n")
        self.assertIn("rare", idx.idf)
        self.assertGreater(idx.idf["rare"], idx.idf["common"])

    def test_search_does_not_mutate_index(self) -> None:
        idx = gi.parse_index(INDEX)
        before = list(idx.entries)
        gi.search(idx, "clustering")
        self.assertEqual(idx.entries, before)


if __name__ == "__main__":
    unittest.main()
