"""MCP-протокол (JSON-RPC 2.0) поверх stdio — минимальный сервер каркаса.

Поддерживается:
    initialize, notifications/initialized, ping, tools/list, tools/call,
    resources/list, resources/read (UI-ресурсы MCP Apps)
Протокол неполный по сравнению с полной спецификацией MCP; ``streamable-http``
— открытый вопрос О-4 SDD (в каркасе не реализуется).

Сети здесь нет: транспорт stdin/stdout (pipe), сетевой I/O — только в clients/.
"""
from __future__ import annotations

import json
import sys
from typing import Any

from . import __version__
from .core.context import ToolContext
from .core.errors import McpgError, SchemaError, ToolNotFoundError, to_mcp_result
from .core.orgid import inject_org_id_property, resolve_org_id
from .core.validate import validate_args
from .resources import ResourceRegistry, default_resources
from .tools.registry import ToolRegistry, default_registry

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "mcpg"


class McpServer:
    def __init__(self, cfg: Any, registry: ToolRegistry | None = None,
                 resources: ResourceRegistry | None = None) -> None:
        self.cfg = cfg
        profile = getattr(cfg, "profile", None)
        self.registry = registry or default_registry(
            None if profile in (None, "dmo") else profile)
        self.resources = resources or default_resources()
        self._client_capabilities: dict[str, Any] | None = None

    # --- методы --------------------------------------------------------------
    def initialize(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if isinstance(params, dict):
            self._client_capabilities = params.get("capabilities") or {}
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"listChanged": False, "subscribe": False},
                "extensions": {"io.modelcontextprotocol/ui": {
                    "mimeTypes": ["text/html;profile=mcp-app"]}},
            },
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
        }

    def resources_list(self) -> dict[str, Any]:
        return self.resources.list()

    def resources_read(self, params: dict[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise SchemaError("resources/read: uri is required")
        return self.resources.read(uri)

    def tools_list(self) -> dict[str, Any]:
        tools = []
        for t in self.registry.all():
            item = t.public()
            if t.meta:
                item["_meta"] = dict(t.meta)
            if self.cfg.dynamic_multi_org:
                item = dict(item)
                item["inputSchema"] = inject_org_id_property(item["inputSchema"])
            tools.append(item)
        return {"tools": tools}

    def tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name") or ""
        args = params.get("arguments") or {}
        tool = self.registry.get(name)
        if tool.meta and tool.meta.get("ui") and self._client_capabilities is not None:
            ext = (self._client_capabilities.get("extensions") or {})
            if "io.modelcontextprotocol/ui" not in ext:
                return {"content": [{"type": "text", "text":
                                     "this client does not display MCP Apps, so "
                                     "render_grafana_app cannot show a view; call a "
                                     "query tool directly for the data"}],
                        "isError": True}
        org = resolve_org_id(self.cfg, args)
        clean = validate_args(tool.contract.input_schema, args, tool=name)
        ctx = ToolContext(cfg=self.cfg, org_id=org)
        try:
            result = tool.handler(clean, ctx)
        except McpgError as err:
            return to_mcp_result(err)
        if isinstance(result, dict) and "content" in result:
            return result
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": False}

    # --- диспетчер -----------------------------------------------------------
    def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        method = request.get("method") or ""
        rid = request.get("id")
        params = request.get("params") or {}
        is_notification = "id" not in request
        try:
            if method == "initialize":
                result = self.initialize(params)
            elif method in ("notifications/initialized", "notifications/cancelled"):
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = self.tools_list()
            elif method == "tools/call":
                result = self.tools_call(params)
            elif method == "resources/list":
                result = self.resources_list()
            elif method == "resources/read":
                result = self.resources_read(params)
            else:
                return _error(rid, -32601, f"method not found: {method}")
        except McpgError as err:
            data = err.to_dict()
            code = -32602 if isinstance(err, (SchemaError, ToolNotFoundError)) else -32603
            return _error(rid, code, err.message, data=data)
        except Exception as err:  # noqa: BLE001 - верхний уровень протокола
            return _error(rid, -32603, f"internal error: {type(err).__name__}")
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def serve(self, stdin: Any = None, stdout: Any = None) -> int:
        inp = stdin or sys.stdin
        out = stdout or sys.stdout
        for line in inp:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
            except json.JSONDecodeError:
                resp: dict[str, Any] | None = _error(None, -32700, "parse error")
            else:
                resp = self.handle(request)
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()
        return 0


def _error(rid: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": err}
