"""Тесты обработчиков docs (D-4, #45): search_docs/get_doc и внешний fetch."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from mcpg.core.config import Config
from mcpg.core.context import ToolContext
from mcpg.tools import _docs_markdown as md
from mcpg.tools import _grafanadocs_index as gi
from mcpg.tools import docs
from mcpg.tools import _util

INDEX = """## Grafana Agent documentation
- [Clustering](https://grafana.com/docs/agent/clustering.md): Learn about clustering
- [Flow](https://grafana.com/docs/agent/flow.md): Flow mode
"""

PAGE = """---
title: Test
---

{{< docs/shared >}}

# Title

Some prose.

## Section

Section text.

### Sub

Sub text.

## Second

Second text.
"""


class DocsHandlerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = ToolContext(cfg=Config(url="http://grafana.test:3000",
                                          api_key="k", org_id=1))
        self.index = gi.parse_index(INDEX)

    @staticmethod
    def _payload(result: dict) -> dict:
        return json.loads(result["content"][0]["text"])

    def test_default_index_url_and_env_override(self) -> None:
        self.assertEqual(docs.DEFAULT_DOCS_INDEX_URL,
                         "https://grafana.com/llms-full.txt")
        with mock.patch.dict(os.environ, {"DOCS_INDEX_URL": "https://example.test/i.txt"}):
            self.assertEqual(docs.docs_index_url(), "https://example.test/i.txt")

    def test_load_index_parses_fetched_text(self) -> None:
        with mock.patch.object(docs, "fetch_url", return_value=INDEX.encode()):
            index = docs.load_index(self.ctx)
        self.assertEqual([p.name for p in index.products], ["Grafana Agent"])
        self.assertEqual(len(index.entries), 2)

    def test_search_no_query_products(self) -> None:
        with mock.patch.object(docs, "load_index", return_value=self.index):
            out = self._payload(docs.search_docs_handler({}, self.ctx))
        self.assertEqual(out["products"], [{"name": "Grafana Agent", "count": 2}])

    def test_search_query_results(self) -> None:
        with mock.patch.object(docs, "load_index", return_value=self.index):
            out = self._payload(docs.search_docs_handler(
                {"query": "clustering"}, self.ctx))
        self.assertEqual(out["results"][0]["title"], "Clustering")
        self.assertEqual(out["results"][0]["url"],
                         "https://grafana.com/docs/agent/clustering.md")

    def test_search_no_results_message(self) -> None:
        with mock.patch.object(docs, "load_index", return_value=self.index):
            out = self._payload(docs.search_docs_handler({"query": "nope"}, self.ctx))
        self.assertEqual(out["message"],
                         "No results found. Try different search terms.")
        with mock.patch.object(docs, "load_index", return_value=self.index):
            out = self._payload(docs.search_docs_handler(
                {"query": "nope", "product": "Grafana Agent"}, self.ctx))
        self.assertIn("Try broadening the product filter", out["message"])

    def test_search_load_error_propagates(self) -> None:
        with mock.patch.object(docs, "load_index",
                               side_effect=_util.ToolError("load docs index: 404")):
            with self.assertRaises(_util.ToolError):
                docs.search_docs_handler({"query": "x"}, self.ctx)

    def test_get_doc_outline(self) -> None:
        with mock.patch.object(docs, "fetch_doc", return_value=md.cleanup(PAGE)):
            out = self._payload(docs.get_doc_handler(
                {"url": "https://grafana.com/docs/page", "outline_only": True}, self.ctx))
        self.assertEqual(out["url"], "https://grafana.com/docs/page")
        self.assertEqual([h["text"] for h in out["headings"]],
                         ["Title", "Section", "Sub", "Second"])
        self.assertEqual(out["headings"][0]["line"], 1)

    def test_get_doc_section_and_range(self) -> None:
        with mock.patch.object(docs, "fetch_doc", return_value=md.cleanup(PAGE)):
            out = self._payload(docs.get_doc_handler(
                {"url": "https://grafana.com/docs/page", "section": "Section"}, self.ctx))
        self.assertIn("## Section", out["content"])
        self.assertNotIn("## Second", out["content"])
        start, end = out["returned_range"]
        self.assertGreaterEqual(start, 1)
        self.assertLessEqual(end, out["total_lines"])
        self.assertEqual(len(out["content"].split("\n")), end - start + 1)

    def test_get_doc_missing_section_raises(self) -> None:
        with mock.patch.object(docs, "fetch_doc", return_value=md.cleanup(PAGE)):
            with self.assertRaises(_util.ToolError) as exc:
                docs.get_doc_handler(
                    {"url": "https://grafana.com/docs/page", "section": "Nope"}, self.ctx)
        self.assertIn("call get_doc with outline_only=true", str(exc.exception))

    def test_fetch_doc_append_md_and_cleanup(self) -> None:
        captured: dict[str, str] = {}

        def fake_fetch(ctx, url, what, *, accept=""):
            captured["url"] = url
            captured["accept"] = accept
            return b"---\ntitle: T\n---\n\n{{< x >}}\n\n# H\n\nText.\n"

        with mock.patch.object(docs, "fetch_url", side_effect=fake_fetch):
            out = docs.fetch_doc(self.ctx, "https://grafana.com/docs/page")
        self.assertEqual(captured["url"], "https://grafana.com/docs/page.md")
        self.assertEqual(captured["accept"], "text/markdown")
        self.assertEqual(out, "# H\n\nText.\n")

    def test_fetch_doc_keeps_query_fragment_and_md(self) -> None:
        urls: list[str] = []

        def fake_fetch(ctx, url, what, *, accept=""):
            urls.append(url)
            return b"# H\n"

        with mock.patch.object(docs, "fetch_url", side_effect=fake_fetch):
            docs.fetch_doc(self.ctx,
                           "https://grafana.com/docs/page.md?v=1#auth")
            docs.fetch_doc(self.ctx, "https://grafana.com/docs/page?v=1#auth")
        self.assertEqual(urls, [
            "https://grafana.com/docs/page.md?v=1#auth",
            "https://grafana.com/docs/page.md?v=1#auth",
        ])

    def test_fetch_doc_rejects_non_grafana_urls(self) -> None:
        bad = (
            "http://grafana.com/docs/page.md",
            "https://evil.example/docs/page.md",
            "https://grafana.com/blog/page.md",
            "https://grafana.com/",
        )
        with mock.patch.object(docs, "fetch_url") as fetch:
            for url in bad:
                with self.subTest(url=url):
                    with self.assertRaises(_util.ToolError):
                        docs.fetch_doc(self.ctx, url)
            fetch.assert_not_called()

    def test_fetch_url_uses_no_grafana_auth(self) -> None:
        calls: dict[str, object] = {}

        class FakeTransport:
            def __init__(self, cfg):
                pass

            def request(self, method, url, **kwargs):
                calls["method"] = method
                calls["url"] = url
                calls["kwargs"] = kwargs
                return mock.Mock(status=200, body=b"{}")

        with mock.patch.object(docs, "HttpTransport", FakeTransport):
            body = docs.fetch_url(self.ctx, "https://grafana.com/llms-full.txt",
                                  "load docs index")
        self.assertEqual(body, b"{}")
        self.assertEqual(calls["method"], "GET")
        self.assertIs(calls["kwargs"]["grafana_auth"], False)
        self.assertEqual(calls["kwargs"]["extra_headers"],
                         {"User-Agent": "mcp-doc-server/0.1"})


if __name__ == "__main__":
    unittest.main()
