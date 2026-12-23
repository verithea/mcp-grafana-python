"""Тесты MCP resources (issue #37, PR-1): list/read/unknown URI."""
from __future__ import annotations

import hashlib
import unittest

from mcpg.core.config import Config
from mcpg.resources.ui import (APP_MIME, GRAFANA_APP_URI,
                               viz_renderer_uri)
from mcpg.server import McpServer


def server() -> McpServer:
    return McpServer(Config(url="http://grafana.test:3000", api_key="k", org_id=1))


class ResourcesTests(unittest.TestCase):
    def test_initialize_capabilities(self):
        init = server().initialize({})
        caps = init["capabilities"]
        self.assertIn("resources", caps)
        self.assertFalse(caps["resources"]["listChanged"])
        self.assertIn("io.modelcontextprotocol/ui", caps["extensions"])
        self.assertIn(APP_MIME, caps["extensions"]["io.modelcontextprotocol/ui"]["mimeTypes"])

    def test_list_has_app_and_renderer(self):
        result = server().handle({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
        resources = result["result"]["resources"]
        uris = {r["uri"] for r in resources}
        self.assertIn(GRAFANA_APP_URI, uris)
        renderer_uri = viz_renderer_uri()
        self.assertIn(renderer_uri, uris)
        app = next(r for r in resources if r["uri"] == GRAFANA_APP_URI)
        self.assertEqual(app["mimeType"], APP_MIME)
        self.assertGreater(app["size"], 1_000_000)
        renderer = next(r for r in resources if r["uri"] == renderer_uri)
        self.assertEqual(renderer["mimeType"], "text/javascript")
        self.assertEqual(renderer["annotations"]["audience"], ["user"])

    def test_read_app_and_renderer_hash(self):
        srv = server()
        app = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "resources/read",
                          "params": {"uri": GRAFANA_APP_URI}})["result"]
        text = app["contents"][0]["text"]
        self.assertIn("<html", text.lower())
        self.assertEqual(app["contents"][0]["mimeType"], APP_MIME)

        uri = viz_renderer_uri()
        renderer = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/read",
                               "params": {"uri": uri}})["result"]
        js = renderer["contents"][0]["text"]
        self.assertEqual(uri.split("-")[-1].removesuffix(".js"),
                         hashlib.sha256(js.encode("utf-8")).hexdigest()[:16])
        self.assertIn("cacheable", renderer)

    def test_unknown_uri_is_32602(self):
        result = server().handle({"jsonrpc": "2.0", "id": 3, "method": "resources/read",
                                  "params": {"uri": "ui://nope/missing.html"}})
        self.assertEqual(result["error"]["code"], -32602)
        self.assertIn("unknown resource", result["error"]["message"])

    def test_missing_uri_is_32602(self):
        result = server().handle({"jsonrpc": "2.0", "id": 4, "method": "resources/read",
                                  "params": {}})
        self.assertEqual(result["error"]["code"], -32602)

    def test_tools_list_unchanged(self):
        tools = server().tools_list()["tools"]
        self.assertEqual(len(tools), 156)
        self.assertEqual(len({t["name"] for t in tools}), 156)


if __name__ == "__main__":
    unittest.main()
