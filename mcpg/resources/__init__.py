"""MCP resources: статические UI-ресурсы (issue #37, 0.2)."""
from .registry import Resource, ResourceNotFound, ResourceRegistry
from .ui import (APP_MIME, GRAFANA_APP_URI, default_resources,
                 viz_renderer_uri)

__all__ = ["Resource", "ResourceNotFound", "ResourceRegistry", "APP_MIME",
           "GRAFANA_APP_URI", "viz_renderer_uri", "default_resources"]
