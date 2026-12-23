"""Домен SDD ``query_datasource`` (1 инструмент) — порт Go ``tools/query_datasource.go``.

Публичный прямой ``query_datasource`` (write; default, не ro): те же
``datasourceUid/queries/from/to``, что у внутреннего chart-исполнителя
``mcpg.charts.query_datasource`` (его использует ``render_grafana_app``).
Один исполнитель на оба пути: публичный handler возвращает результат
``datasourceUid/results/from/to``; ошибки валидации/бэкенда — как у внутреннего.
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.context import ToolContext
from . import _util

MODULE = "new_datasource_values"

from datetime import datetime, timedelta, timezone


def _time(value: Any, is_end: bool) -> datetime:
    now = datetime.now(timezone.utc)
    text = str(value or "").strip()
    if not text:
        return now if is_end else now - timedelta(hours=1)
    parsed = _util.parse_time_param(text, is_end=is_end)
    return parsed or (now if is_end else now - timedelta(hours=1))


def query_datasource(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Исполнитель chart-запроса: queries → /api/ds/query (общий для App и тула)."""
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    queries = args.get("queries")
    if not isinstance(queries, list) or not queries:
        raise _util.ToolError("queries is required and must not be empty")
    from_ = _time(args.get("from"), False)
    to = _time(args.get("to"), True)
    prepared = []
    for i, query in enumerate(queries):
        if not isinstance(query, dict):
            raise _util.ToolError(f"queries[{i}] must be an object")
        item = dict(query)
        item.setdefault("refId", chr(ord("A") + i))
        item.setdefault("datasource", {"uid": uid})
        prepared.append(item)
    response = _util.json_body(_util.grafana_request(
        ctx, "POST", "/api/ds/query",
        json_payload={"queries": prepared,
                      "from": str(int(from_.timestamp() * 1000)),
                      "to": str(int(to.timestamp() * 1000))},
        args=args, what="datasource query"))
    return {"datasourceUid": uid, "results": (response or {}).get("results") or {},
            "from": from_.isoformat().replace("+00:00", "Z"),
            "to": to.isoformat().replace("+00:00", "Z")}


def query_datasource_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``query_datasource``: POST /api/ds/query через общий chart-исполнитель."""
    result = query_datasource(args, ctx)
    return _util.ok(result, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "queryDatasourceValues": query_datasource_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
