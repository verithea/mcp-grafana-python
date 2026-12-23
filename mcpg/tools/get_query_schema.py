"""Домен SDD ``get_query_schema`` (1 read-инструмент) — порт Go ``tools/query_schema.go``.

Описание query-объекта datasource: заметки для типов, чья модель не в бандле
плагина; декларативная спецификация backend-плагина; до 3 примеров запросов
из дашбордов. Разбор source map фронтенда плагина в Python-порт не перенесён:
для таких плагинов возвращается заметка и примеры.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from ..core.context import ToolContext
from . import _util

MODULE = "get_query_schema"

PROMETHEUS_NOTES = """Query object fields:
  expr: the PromQL expression.
  range, instant: true for a query over the whole time range, or for one value at its end. Set one.
  legendFormat: series name template, e.g. "{{job}}". Optional.
  format: "time_series" (default), "table" or "heatmap". Optional.
  interval: the smallest step, e.g. "1m". Optional.
  exemplar: true to also return exemplars. Optional.
Example: {"refId":"A","expr":"sum by (job) (up)","range":false,"instant":true}
Example: {"refId":"B","expr":"sum by (job) (up)","range":true,"instant":false,"legendFormat":"{{job}}"}}"""

LOKI_NOTES = """Query object fields:
  expr: the LogQL expression.
  queryType: "range" for the whole time range, or "instant".
  maxLines, direction, legendFormat, step: optional.
Example: {"refId":"A","expr":"sum(count_over_time({job=~\\".+\\"}[5m]))","queryType":"range"}"""

SQL_CORE_NOTES = """Query object fields:
  rawSql: the SQL. Macros: $__timeFilter(column), $__timeGroupAlias(column, '1m'), $__interval.
  format: "table", or "time_series".
Example: {"refId":"A","rawSql":"SELECT 1 AS value","format":"table"}"""

SHARED_SQL_NOTES = """The query is SQLQuery from @grafana/plugin-ui. Query object fields:
  rawSql, format ("table" or "time_series"), dataset/table (optional).
Example: {"refId":"A","rawSql":"SELECT 1 AS value","format":"table","rawQuery":true}"""

ELASTICSEARCH_NOTES = """Query object fields:
  query, timeField, metrics, bucketAggs.
Example: {"refId":"A","query":"","metrics":[{"id":"1","type":"count"}],"bucketAggs":[{"id":"2","type":"date_histogram","field":"@timestamp","settings":{"interval":"auto"}}]}"""

JAEGER_NOTES = """Query object fields:
  queryType ("search" or "dependencyGraph"), query (trace ID), service, operation, tags, minDuration, maxDuration, limit.
Example: {"refId":"A","queryType":"dependencyGraph"}"""

ZIPKIN_NOTES = """Query object fields:
  query (trace ID), queryType ("traceID").
Example: {"refId":"A","queryType":"traceID","query":"0123456789abcdef"}"""

OPENTSDB_NOTES = """Query object fields:
  metric, aggregator, downsampleAggregator, downsampleInterval, tags, shouldComputeRate.
Example: {"refId":"A","metric":"sys.cpu.user","aggregator":"sum"}"""

REDIS_NOTES = """Query object fields:
  type ("command" or "cli"), command, keyName, field, filter, section, query.
Example: {"refId":"A","type":"command","command":"info"}"""

QUERY_NOTES: dict[str, str] = {
    "prometheus": PROMETHEUS_NOTES,
    "loki": LOKI_NOTES,
    "grafana-postgresql-datasource": SQL_CORE_NOTES,
    "postgres": SQL_CORE_NOTES,
    "mysql": SQL_CORE_NOTES,
    "mssql": SQL_CORE_NOTES,
    "elasticsearch": ELASTICSEARCH_NOTES,
    "jaeger": JAEGER_NOTES,
    "zipkin": ZIPKIN_NOTES,
    "opentsdb": OPENTSDB_NOTES,
    "redis-datasource": REDIS_NOTES,
}

DECLARATIVE_SHAPE = ("Query object: {\"serviceId\":\"<service>\",\"queryType\":\"<query>\","
                     "\"params\":{\"<key>\":<value>}}, plus refId.")
MAX_SPEC_DESCRIPTION = 100
MAX_EXAMPLES = 3
MAX_EXAMPLE_BYTES = 1200
MAX_EXAMPLE_DASHBOARDS = 5
_DASHBOARD_TARGET_KEYS = {"hide", "key", "datasourceId", "refId"}
RESOURCE_SPEC_RE = re.compile(r"/resources/")


def _get(ctx: ToolContext, path: str, args: dict[str, Any], what: str) -> Any:
    resp = _util.grafana_request(ctx, "GET", path, args=args, what=what)
    if getattr(resp, "status", 200) >= 400:
        raise _util.ToolError(f"{what}: status {resp.status}")
    return _util.json_body(resp)


def _shorten(text: str, max_len: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= max_len:
        return text
    cut = text[:max_len]
    i = cut.rfind(" ")
    if i > max_len // 2:
        cut = cut[:i]
    return cut + "…"


def _option_values(options: Any) -> str:
    values = []
    for option in options or []:
        if isinstance(option, dict):
            option = option.get("value")
        if option is None:
            continue
        values.append(json.dumps(option, ensure_ascii=False))
        if len(values) == 10:
            values.append("…")
            break
    return ", ".join(values)


def _declarative(ctx: ToolContext, uid: str, query_id: str, args: dict[str, Any]) -> dict[str, Any]:
    base = f"/api/datasources/uid/{uid}/resources/spec/query"
    try:
        spec = _get(ctx, base, args, "query definitions")
    except Exception as exc:  # noqa: BLE001 - заметка вместо падения, как в Go
        return {"source": "no query model found",
                "text": "The plugin's query definitions could not be read: " + str(exc)}
    services = spec.get("services") or []
    defs = spec.get("$defs") or {}
    services_def = defs.get("services") or {}
    queries_def = defs.get("queries") or {}
    if not query_id:
        lines = [DECLARATIVE_SHAPE,
                 "Services and their queries; pass a query as type to see its params:"]
        for sid in services:
            svc = services_def.get(sid) or {}
            lines.append(f"{sid}" + (f" ({svc['name']})" if svc.get("name") and svc["name"] != sid else "")
                         + (f": a {svc.get('type')} service with no query list" if not svc.get("queries") else ":"))
            for qid in svc.get("queries") or []:
                desc = _shorten((queries_def.get(qid) or {}).get("description") or "", MAX_SPEC_DESCRIPTION)
                lines.append(f"  {qid}" + (f": {desc}" if desc else ""))
        return {"source": "query definitions from the plugin's backend", "text": "\n".join(lines)}
    try:
        query = _get(ctx, base + "/" + query_id, args, "query definition")
    except Exception as exc:  # noqa: BLE001
        raise _util.ToolError(f"query {query_id!r}: {exc}") from exc
    service = ""
    for sid in services:
        if query_id in (services_def.get(sid) or {}).get("queries") or []:
            service = sid
    if not service:
        raise _util.ToolError(f"no service of this data source offers query {query_id!r}")
    lines = [f"Query object: {{\"serviceId\":\"{service}\",\"queryType\":\"{query_id}\","
             "\"params\":{...}}, plus refId."]
    if query.get("description"):
        lines.append(str(query["description"]))
    params = query.get("params") or []
    lines.append("No params." if not params else "params:")
    for p in params:
        attrs = []
        typ = p.get("type") or ""
        if typ:
            if p.get("itemType"):
                typ += " of " + p["itemType"]
            attrs.append(typ)
        if p.get("required"):
            attrs.append("required")
        if p.get("default") not in (None, ""):
            attrs.append("default " + json.dumps(p["default"], ensure_ascii=False))
        opts = _option_values(p.get("options"))
        if opts:
            attrs.append("one of " + opts)
        line = "  " + str(p.get("key") or "")
        if attrs:
            line += " (" + ", ".join(attrs) + ")"
        desc = _shorten(p.get("description") or p.get("name") or "", MAX_SPEC_DESCRIPTION)
        if desc:
            line += ": " + desc
        if p.get("placeholder"):
            line += " e.g. " + _shorten(str(p["placeholder"]), MAX_SPEC_DESCRIPTION)
        lines.append(line)
    return {"source": "query definitions from the plugin's backend", "text": "\n".join(lines),
            "examples_for": query_id}


def _search_dashboards(ctx: ToolContext, ds_type: str, args: dict[str, Any]) -> list[dict[str, Any]]:
    path = (f"/api/search?type=dash-db&query={ds_type}&limit={MAX_EXAMPLE_DASHBOARDS}")
    try:
        hits = _get(ctx, path, args, "dashboard examples search")
    except Exception:  # noqa: BLE001 - примеры бонус
        return []
    if not isinstance(hits, list):
        return []
    out: list[dict[str, Any]] = []
    for hit in hits[:MAX_EXAMPLE_DASHBOARDS]:
        uid = str((hit or {}).get("uid") or "")
        if not uid:
            continue
        try:
            dash = _get(ctx, f"/api/dashboards/uid/{uid}", args, "dashboard for examples")
        except Exception:  # noqa: BLE001
            continue
        for panel in _walk_panels((dash or {}).get("dashboard") or {}):
            for target in panel.get("targets") or []:
                if not isinstance(target, dict):
                    continue
                ds = target.get("datasource")
                ds_uid = ds.get("uid") if isinstance(ds, dict) else ds
                ds_typ = ds.get("type") if isinstance(ds, dict) else None
                if not ds_uid and not ds_typ:
                    continue
                t = {k: v for k, v in target.items() if k not in _DASHBOARD_TARGET_KEYS}
                if t.get("queryType") == "upload":
                    continue
                if len(json.dumps(t, ensure_ascii=False)) > MAX_EXAMPLE_BYTES:
                    continue
                out.append({"target": t, "uid": ds_uid or "", "type": ds_typ or "",
                            "own": ds_uid == args.get("_uid", ""),
                            "queryType": str(t.get("queryType") or "")})
    return out


def _walk_panels(dashboard: dict[str, Any]) -> list[dict[str, Any]]:
    panels: list[dict[str, Any]] = []
    stack = list(dashboard.get("panels") or [])
    while stack:
        panel = stack.pop()
        if not isinstance(panel, dict):
            continue
        panels.append(panel)
        stack.extend(panel.get("panels") or [])
    return panels


def _examples(ctx: ToolContext, uid: str, ds_type: str, query_type: str, args: dict[str, Any]) -> list[dict[str, Any]]:
    found = []
    for ex in _search_dashboards(ctx, ds_type, {**args, "_uid": uid}):
        if query_type and ex["queryType"] != query_type:
            continue
        target = ex["target"]
        if not target:
            continue
        found.append(ex)
    found.sort(key=lambda e: 0 if e["own"] else 1)
    out: list[dict[str, Any]] = []
    shapes: set[str] = set()
    for ex in found:
        target = ex["target"]
        shape = ex["queryType"] + "|" + ",".join(sorted(target))
        if shape in shapes:
            continue
        shapes.add(shape)
        t = dict(target)
        t["refId"] = chr(ord("A") + len(out))
        out.append(t)
        if len(out) >= MAX_EXAMPLES:
            break
    return out


def _render_examples(examples: list[dict[str, Any]]) -> str:
    if not examples:
        return "No dashboard queries for this data source type were found.\n"
    lines = [json.dumps(e, ensure_ascii=False) for e in examples]
    head = "Queries from dashboards on this Grafana"
    if any("$" in line for line in lines):
        head += " (replace $variables with values)"
    return head + ":\n" + "".join(line + "\n" for line in lines)


def _schema(ctx: ToolContext, ds: dict[str, Any], ds_type: str, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
    if ds_type in QUERY_NOTES:
        if name:
            raise _util.ToolError(f"{ds_type} has no named types to show; its query is the one described without a type")
        return {"source": "query object fields", "text": QUERY_NOTES[ds_type]}, name
    spec = _declarative(ctx, ds["uid"], name, args)
    if spec.get("source") != "no query model found":
        return spec, spec.get("examples_for", "")
    return spec, name


def _plugin_version(ctx: ToolContext, ds_type: str, args: dict[str, Any]) -> tuple[str, str]:
    try:
        settings = _get(ctx, f"/api/plugins/{ds_type}/settings", args, "plugin settings")
    except Exception as exc:  # noqa: BLE001
        return "", str(exc)
    return str((settings.get("info") or {}).get("version") or ""), ""


def get_query_schema_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    name = str(args.get("type") or "").strip()
    ds = _util.datasource(uid, ctx, args)
    ds_type = str(ds.get("type") or "")
    ds_name = str(ds.get("name") or ds_type)
    version = ""
    schema, examples_for = _schema(ctx, ds, ds_type, name, args)
    if schema.get("source") == "no query model found" and ds_type not in QUERY_NOTES:
        version, err = _plugin_version(ctx, ds_type, args)
        if err:
            schema = {"source": "no query model found",
                      "text": "The plugin's settings could not be read: " + err}
        else:
            schema = {"source": "no query model found",
                      "text": "The plugin's query model is not read by this Python port; "
                              "use the dashboard queries below as the model."}
    header_version = f" {version}" if version else ""
    text = f"{ds_name} ({ds_type}{header_version}): {schema.get('source')}\n{schema.get('text')}\n"
    if examples_for != "\x00":
        text += _render_examples(_examples(ctx, uid, ds_type, examples_for, args))
    return {"content": [{"type": "text", "text": text}], "isError": False}


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "getQuerySchema": get_query_schema_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
