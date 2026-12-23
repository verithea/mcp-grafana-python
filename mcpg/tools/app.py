"""render_grafana_app: вызов источника и UI-конверт (issue #37, PR-4)."""
from __future__ import annotations

import json
from typing import Any

import mcpg_spec

from ..charts.query_datasource import query_datasource
from ..core.context import ToolContext
from . import _util

APP_URI = "ui://grafana/app.html"


def _render_contract():
    for contract in mcpg_spec.load_contracts():
        if (contract.go_handler or "") == "renderGrafanaApp":
            return contract
    raise _util.ToolError("render_grafana_app contract is missing")


def _source_names(contract) -> list[str]:
    props = (contract.input_schema or {}).get("properties") or {}
    tool = props.get("toolName") or {}
    return [str(n) for n in (tool.get("enum") or [])]


def _internal_source(names: list[str], registry) -> str | None:
    # v2.10.0: источник чарта, который в апстриме стал публичным контрактом-
    # заглушкой, 0.2-путь по-прежнему исполняет внутренним исполнителем.
    # Имя берём из источника, а не литералом: признак — контракт без Go-обработчика
    # (заглушка), объявленный в sources render_grafana_app.
    known = set(registry.names())
    # write-источник приложения (query values) — всегда внутренний chart-исполнитель,
    # даже когда его контракт уже реализован публично (v2.10.0+).
    for name in names:
        if name not in known:
            continue
        tool = registry.get(name)
        contract = getattr(tool, "contract", None)
        if contract is not None and getattr(contract, "access", "") == "write":
            return name
    for name in names:
        if name not in known:
            continue
        tool = registry.get(name)
        contract = getattr(tool, "contract", None)
        if getattr(tool, "is_stub", False) and contract is not None and not (contract.go_handler or "").strip():
            return name
    for name in names:
        if name not in known:
            return name
    return None


def _app_text(tool_name: str, payload: Any) -> str:
    return (f"Sent the {tool_name} result to the Grafana App. The view draws after "
            f"this result.")


def render_grafana_app_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``renderGrafanaApp``: источник → structuredContent + текст."""
    from .registry import default_registry

    tool_name = str(args.get("toolName") or "")
    arguments = args.get("arguments")
    if not isinstance(arguments, dict):
        raise _util.ToolError("arguments must be an object")
    if "orgId" in arguments:
        raise _util.ToolError("orgId belongs on render_grafana_app, outside arguments")
    contract = _render_contract()
    names = _source_names(contract)
    if tool_name not in names:
        raise _util.ToolError(f"tool {tool_name!r} is not an enabled app source")
    registry = default_registry()
    internal = _internal_source(names, registry)
    if tool_name == internal:
        if not arguments:
            schema = json.dumps({"type": "object", "properties": {
                "datasourceUid": {"type": "string"},
                "queries": {"type": "array"}}, "required": ["datasourceUid", "queries"]})
            return {"content": [{"type": "text", "text":
                                 f"Schema of arguments: {schema}\nCall "
                                 f"render_grafana_app again with toolName "
                                 f"{tool_name!r} and arguments of this schema."}],
                    "isError": True}
        payload = query_datasource(arguments, ctx)
    else:
        if tool_name not in registry.names():
            raise _util.ToolError(f"tool {tool_name!r} is not enabled")
        result = registry.get(tool_name).handler(arguments, ctx)
        if result.get("isError"):
            return result
        text = (result.get("content") or [{}])[0].get("text") or "{}"
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise _util.ToolError(f"source result is not JSON: {exc}") from exc
    return {"content": [{"type": "text", "text": _app_text(tool_name, payload)}],
            "structuredContent": payload, "isError": False}
