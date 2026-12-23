"""UI-ресурсы Grafana App: app.html и viz-renderer.js."""
from __future__ import annotations

from functools import lru_cache
from importlib import resources

from .registry import Resource, ResourceRegistry

APP_MIME = "text/html;profile=mcp-app"
GRAFANA_APP_URI = "ui://grafana/app.html"
VIZ_RENDERER_MIME = "text/javascript"
VIZ_RENDERER_TTL_MS = 7 * 24 * 60 * 60 * 1000


def _read(name: str) -> str:
    return resources.files("mcpg").joinpath("data", "ui", name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def viz_renderer_hash() -> str:
    return _read("viz-renderer.hash").strip()


def viz_renderer_uri() -> str:
    return f"ui://grafana/viz-renderer-{viz_renderer_hash()}.js"


@lru_cache(maxsize=1)
def _app_text() -> str:
    return _read("app.html")


@lru_cache(maxsize=1)
def _renderer_text() -> str:
    return _read("viz-renderer.js")


def app_resource() -> Resource:
    text = _app_text()
    return Resource(
        uri=GRAFANA_APP_URI, name="Grafana App", title="Grafana App",
        description="Interactive metrics charts and trace waterfall",
        mime_type=APP_MIME, size=len(text), loader=_app_text,
        meta={"ui": {"csp": {"connectDomains": [],
                             "resourceDomains": ["data:"]}}},
    )


def viz_renderer_resource() -> Resource:
    text = _renderer_text()
    return Resource(
        uri=viz_renderer_uri(), name="Grafana App viz Renderer",
        title="Grafana App viz Renderer",
        description="Script that the Grafana App loads to draw query_datasource "
                    "results. It is not for the chat.",
        mime_type=VIZ_RENDERER_MIME, size=len(text), loader=_renderer_text,
        annotations={"audience": ["user"]},
        cacheable={"ttlMs": VIZ_RENDERER_TTL_MS, "cacheScope": "public"},
    )


def default_resources() -> ResourceRegistry:
    registry = ResourceRegistry()
    registry.register(app_resource())
    registry.register(viz_renderer_resource())
    return registry
