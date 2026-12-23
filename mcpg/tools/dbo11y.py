"""Домен dbo11y: Grafana Database Observability (issue #11).

Порт Go ``tools/dbo11y.go``: 6 read-инструментов. Ответы API отдаются как
``data`` из конверта ``{"status","data"}`` без повторного объявления структур.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..core.context import ToolContext
from . import _util

DOMAIN_GO = "AddDbo11yTools"
MODULE = "dbo11y"
TOOL_COUNT = 6
GO_LOCATIONS = ()
BASE = "/api/plugins/grafana-dbo11y-app/resources/api/v1"


def _get(ctx: ToolContext, args: dict[str, Any], path: str,
         params: dict[str, Any] | None = None) -> Any:
    resp = _util.grafana_request(ctx, "GET", BASE + path,
                                 params={k: v for k, v in (params or {}).items()
                                         if v not in (None, "", [])},
                                 args=args, what=f"dbo11y {path}")
    payload = _util.json_body(resp)
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def _id(tool: str, name: str, value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise _util.ToolError(f"{tool}: {name} is required")
    return text


def _time(value: Any, *, is_end: bool) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text.isdigit():
        return text + "000" if len(text) <= 11 else text
    try:
        dt = _util.parse_time_param(text, is_end=is_end)
    except _util.TimeParseError as exc:
        raise _util.ToolError(f"invalid {'to' if is_end else 'from'}: {exc}") from exc
    return str(int(dt.timestamp() * 1000))


def _window(args: dict[str, Any]) -> dict[str, str]:
    return {"from": _time(args.get("from"), is_end=False),
            "to": _time(args.get("to"), is_end=True)}


def _labels_error(labels: Any) -> None:
    reserved = {"datasource", "from", "to"}
    import re
    pattern = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    for name, value in (labels or {}).items():
        if value in (None, ""):
            continue
        if name in reserved:
            raise _util.ToolError(
                f"labels key {name!r} is reserved as a request parameter, not a label")
        if not pattern.match(str(name)) or str(name).startswith("__"):
            raise _util.ToolError(
                f"labels key {name!r} is not a valid label name: use letters, digits "
                f"and underscores, not starting with a digit or two underscores")


def listDbo11yInstances_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listDbo11yInstances``."""
    _labels_error(args.get("labels"))
    params: dict[str, Any] = dict(args.get("labels") or {})
    for key in ("server_id", "instance", "engine", "engine_version",
                "db_instance_identifier", "provider_name", "provider_account",
                "provider_region", "datasource"):
        if args.get(key) not in (None, ""):
            params[key] = args[key]
    params.update(_window(args))
    instances = _get(ctx, args, "/instances", params) or []
    limit = int(args.get("limit") or 0) or 50
    limit = min(limit, 200)
    total = len(instances)
    return _util.ok({"total": total, "returned": min(total, limit),
                     "truncated": total > limit,
                     "instances": instances[:limit]}, args).to_mcp()


def getDbo11yInstance_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getDbo11yInstance``."""
    server_id = _id("getDbo11yInstance", "server_id", args.get("server_id"))
    params = {"datasource": args.get("datasource"),
              "to": _time(args.get("to"), is_end=True)}
    return _util.ok(_get(ctx, args, f"/instances/{quote(server_id, safe='')}", params),
                    args).to_mcp()


def getDbo11yInstanceDetail_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getDbo11yInstanceDetail``: sessions/wait_events."""
    op = str(args.get("operation") or "")
    if op not in ("sessions", "wait_events"):
        raise _util.ToolError(
            f"getDbo11yInstanceDetail: unknown operation {op!r}, "
            f"must be one of: sessions, wait_events")
    server_id = _id("getDbo11yInstanceDetail", "server_id", args.get("server_id"))
    params: dict[str, Any] = {"datasource": args.get("datasource")}
    params.update(_window(args))
    if op == "wait_events":
        params["limit"] = str(int(args.get("limit") or 0) or 10)
        params["loki"] = args.get("loki")
    path = f"/instances/{quote(server_id, safe='')}/{op.replace('_', '-')}"
    return _util.ok(_get(ctx, args, path, params), args).to_mcp()


def listDbo11yTopQueries_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listDbo11yTopQueries``."""
    server_id = _id("listDbo11yTopQueries", "server_id", args.get("server_id"))
    params: dict[str, Any] = {
        "limit": str(int(args.get("limit") or 0) or 10),
        "datasource": args.get("datasource"), "loki": args.get("loki"),
    }
    params.update(_window(args))
    return _util.ok(_get(ctx, args, f"/instances/{quote(server_id, safe='')}/queries",
                         params), args).to_mcp()


_DBO11Y_QUERY_OPS = {
    "samples": "samples", "explain_plan": "explain-plan",
    "wait_events": "wait-events", "schema": "schema", "timeline": "timeline",
}


def getDbo11yQueryDetail_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getDbo11yQueryDetail``: samples/explain_plan/wait_events/schema/timeline."""
    op = str(args.get("operation") or "")
    route = _DBO11Y_QUERY_OPS.get(op)
    if route is None:
        raise _util.ToolError(
            f"getDbo11yQueryDetail: unknown operation {op!r}, must be one of: "
            f"{', '.join(_DBO11Y_QUERY_OPS)}")
    server_id = _id("getDbo11yQueryDetail", "server_id", args.get("server_id"))
    query_id = _id("getDbo11yQueryDetail", "query_id", args.get("query_id"))
    params: dict[str, Any] = {"database": args.get("database"),
                              "engine": args.get("engine")}
    params.update(_window(args))
    if op == "timeline":
        params["datasource"] = args.get("datasource")
        if args.get("step"):
            params["step"] = args["step"]
    else:
        params["loki"] = args.get("loki")
    if op == "samples":
        params["limit"] = str(int(args.get("limit") or 0) or 5)
    path = (f"/instances/{quote(server_id, safe='')}/queries/"
            f"{quote(query_id, safe='')}/{route}")
    return _util.ok(_get(ctx, args, path, params), args).to_mcp()


def listDbo11yRecommendations_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listDbo11yRecommendations``."""
    include = [("requests" if str(v) == "next_steps" else str(v))
               for v in (args.get("include") or [])]
    params: dict[str, Any] = {}
    for key in ("status", "severity", "category", "type", "scope", "include"):
        values = include if key == "include" else args.get(key)
        if values:
            params[key] = list(values)
    for key in ("server_id", "service", "env", "site", "instance",
                "db_instance_identifier", "database", "query_id", "sort",
                "datasource"):
        if args.get(key) not in (None, ""):
            params[key] = args[key]
    limit = int(args.get("limit") or 0) or 10
    if include:
        if limit > 10:
            raise _util.ToolError("with include, limit must be at most 10")
    params["limit"] = str(min(limit, 100))
    params.update(_window(args))
    data = _get(ctx, args, "/recommendations", params)
    return _util.ok(data, args).to_mcp()


HANDLERS = {
    "listDbo11yInstances": listDbo11yInstances_handler,
    "getDbo11yInstance": getDbo11yInstance_handler,
    "getDbo11yInstanceDetail": getDbo11yInstanceDetail_handler,
    "listDbo11yTopQueries": listDbo11yTopQueries_handler,
    "getDbo11yQueryDetail": getDbo11yQueryDetail_handler,
    "listDbo11yRecommendations": listDbo11yRecommendations_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
