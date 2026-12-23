"""Домен azuremonitor: Azure Monitor datasource через /api/ds/query (issue #11)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddAzureMonitorTools"
MODULE = "azure_monitor"
TOOL_COUNT = 3
GO_LOCATIONS = ()
DS_TYPE = "grafana-azure-monitor-datasource"
DEFAULT_LIMIT = 100
MAX_LA_LIMIT = 1000
MAX_ARG_LIMIT = 999
DEFAULT_TIME_COLUMN = "TimeGenerated"
_RENDER = re.compile(r"(?i)\|\s*render\b")
_TIMEGRAIN = re.compile(
    r"^P([0-9]+W|([0-9]+Y)?([0-9]+M)?([0-9]+D)?(T([0-9]+H)?([0-9]+M)?([0-9]+([.,][0-9]+)?S)?)?)$")


def _backend(args: dict[str, Any], ctx: ToolContext) -> None:
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype != DS_TYPE:
        raise _util.ToolError(f"datasource {uid} is of type {dtype}, not {DS_TYPE}")


def _limit(value: Any, maximum: int) -> int:
    try:
        limit = int(value or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return DEFAULT_LIMIT
    return min(limit, maximum)


def _time_range(start: Any, end: Any, *, default_from: timedelta) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    to = _util.parse_time_param(str(end), is_end=True) if str(end or "").strip() else now
    if to is None:
        to = now
    from_ = (_util.parse_time_param(str(start), is_end=False)
             if str(start or "").strip() else to - default_from)
    if from_ is None:
        from_ = to - default_from
    if not to > from_:
        raise _util.ToolError("end time must be after start time")
    return from_, to


def _kql(query: Any) -> str:
    text = str(query or "")
    if not text.strip():
        raise _util.ToolError("query is required")
    if _RENDER.search(text):
        raise _util.ToolError(
            "the render operator is not supported: remove the '| render ...' clause, "
            "the tool returns rows")
    return text.rstrip("; \t\r\n")


def _with_take(query: str, n: int) -> str:
    return f"{query}\n| take {n}"


def _run(ctx: ToolContext, args: dict[str, Any], uid: str, query: dict[str, Any],
         from_: datetime, to: datetime) -> tuple[list[str], list[dict[str, Any]]]:
    response = sql._ds_query(ctx, args, from_, to, query)
    return sql._frames_to_rows(response)


def _result(columns: list[str], rows: list[dict[str, Any]], limit: int,
            args: dict[str, Any]) -> dict[str, Any]:
    truncated = len(rows) > limit
    rows = rows[:limit]
    return _util.ok({"columns": columns, "rows": rows, "rowCount": len(rows),
                     "limit": limit, "truncated": truncated}, args).to_mcp()


def query_azure_log_analytics_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryAzureLogAnalytics``: KQL через Azure Log Analytics."""
    uid = str(args.get("datasourceUid") or "").strip()
    _backend(args, ctx)
    query = _kql(args.get("query"))
    resources = args.get("resources") or []
    if not isinstance(resources, list) or not resources or any(
            not str(r or "").strip() for r in resources):
        raise _util.ToolError(
            "resources is required: pass at least one Log Analytics workspace or "
            "resource ID, with no empty entries")
    from_, to = _time_range(args.get("start"), args.get("end"),
                            default_from=timedelta(hours=1))
    limit = _limit(args.get("limit"), MAX_LA_LIMIT)
    time_column = str(args.get("timeColumn") or "") or DEFAULT_TIME_COLUMN
    payload = {
        "refId": "A",
        "datasource": {"uid": uid, "type": DS_TYPE},
        "queryType": "Azure Log Analytics",
        "azureLogAnalytics": {
            "query": _with_take(query, limit + 1),
            "resources": [str(r) for r in resources],
            "resultFormat": "table",
            "dashboardTime": True,
            "timeColumn": time_column,
        },
    }
    columns, rows = _run(ctx, args, uid, payload, from_, to)
    return _result(columns, rows, limit, args)


def query_azure_resource_graph_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryAzureResourceGraph``: KQL по инвентарю ресурсов."""
    uid = str(args.get("datasourceUid") or "").strip()
    _backend(args, ctx)
    query = _kql(args.get("query"))
    limit = _limit(args.get("limit"), MAX_ARG_LIMIT)
    payload: dict[str, Any] = {
        "refId": "A",
        "datasource": {"uid": uid, "type": DS_TYPE},
        "queryType": "Azure Resource Graph",
        "azureResourceGraph": {"query": _with_take(query, limit + 1),
                               "resultFormat": "table"},
    }
    if args.get("subscriptions"):
        payload["subscriptions"] = [str(s) for s in args["subscriptions"]]
    now = datetime.now(timezone.utc)
    columns, rows = _run(ctx, args, uid, payload, now - timedelta(hours=1), now)
    return _result(columns, rows, limit, args)


def _metric_query(uid: str, args: dict[str, Any]) -> dict[str, Any]:
    resource_id = str(args.get("resourceId") or "")
    parts = resource_id.split("/")
    if (len(parts) < 9 or len(parts) % 2 == 0 or parts[0] != ""
            or parts[1].lower() != "subscriptions"
            or parts[3].lower() != "resourcegroups"
            or parts[5].lower() != "providers"):
        raise _util.ToolError(
            "resourceId must be a full ARM resource ID under a subscription and "
            "resource group")
    for part in parts[1:]:
        if not part or part.strip() != part or part in (".", "..") \
                or any(ch in part for ch in "\\%?#") or any(ord(ch) < 32 for ch in part):
            raise _util.ToolError("resourceId contains an invalid path segment")
    namespace = [parts[6]]
    names: list[str] = []
    for i in range(7, len(parts), 2):
        if parts[i].lower() == "providers":
            raise _util.ToolError(
                "resourceId must contain one provider block; extension resources "
                "are unsupported")
        namespace.append(parts[i])
        names.append(parts[i + 1])
    return {
        "refId": "A",
        "datasource": {"uid": uid, "type": DS_TYPE},
        "queryType": "Azure Monitor",
        "subscription": parts[2],
        "azureMonitor": {
            "resources": [{
                "subscription": parts[2], "resourceGroup": parts[4],
                "resourceName": "/".join(names),
                "metricNamespace": "/".join(namespace),
            }],
            "metricNamespace": "/".join(namespace),
            "metricName": str(args.get("metricName")),
            "aggregation": str(args.get("aggregation")),
            "timeGrain": str(args.get("timeGrain")),
        },
    }


def query_azure_monitor_metrics_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryAzureMonitorMetrics``: одна метрика одного ресурса ARM."""
    uid = str(args.get("datasourceUid") or "").strip()
    _backend(args, ctx)
    metric_name = str(args.get("metricName") or "").strip()
    if not metric_name or "," in metric_name:
        raise _util.ToolError("metricName must be one Azure metric API name")
    aggregation = str(args.get("aggregation") or "")
    if aggregation not in ("Average", "Total", "Minimum", "Maximum", "Count"):
        raise _util.ToolError(
            "aggregation must be Average, Total, Minimum, Maximum, or Count")
    time_grain = str(args.get("timeGrain") or "").strip()
    if (not _TIMEGRAIN.match(time_grain) or time_grain == "P"
            or time_grain.endswith("T")):
        raise _util.ToolError("timeGrain must be an ISO 8601 duration such as PT1M")
    from_, to = _time_range(args.get("start"), args.get("end"),
                            default_from=timedelta(hours=1))
    payload = _metric_query(uid, args)
    response = sql._ds_query(ctx, args, from_, to, payload)
    results = response.get("results") or {}
    reply = results.get("A") or {}
    if reply.get("error"):
        raise _util.ToolError(f"query error (refId=A): {reply['error']}")
    series: list[dict[str, Any]] = []
    samples: list[tuple[int, float | None, int]] = []
    for frame in reply.get("frames") or []:
        fields = (frame.get("schema") or {}).get("fields") or []
        values = (frame.get("data") or {}).get("values") or []
        time_idx = next((i for i, f in enumerate(fields)
                         if str(f.get("type") or "") == "time"), -1)
        value_idx = next((i for i, f in enumerate(fields)
                          if str(f.get("type") or "") in ("number", "nullable")), -1)
        if time_idx < 0 or value_idx < 0:
            continue
        labels = dict(fields[value_idx].get("labels") or {})
        unit = str(((fields[value_idx].get("config") or {}).get("unit")) or "")
        series_index = len(series)
        series.append({"metricName": metric_name, "labels": labels,
                       **({"unit": unit} if unit else {}), "samples": []})
        times = values[time_idx] if time_idx < len(values) else []
        vals = values[value_idx] if value_idx < len(values) else []
        for i in range(min(len(times), len(vals))):
            try:
                ts = int(datetime.fromisoformat(str(times[i]).replace("Z", "+00:00")).timestamp() * 1000)
            except (TypeError, ValueError):
                continue
            value = vals[i]
            samples.append((ts, float(value) if isinstance(value, (int, float)) else None,
                            series_index))
    if len(samples) > 1000:
        samples.sort(key=lambda s: s[0], reverse=True)
        samples = samples[:1000]
        truncated = True
    else:
        truncated = False
    samples.sort(key=lambda s: s[0])
    for ts, value, idx in samples:
        series[idx]["samples"].append({"timestampMs": ts, "value": value})
    series = [s for s in series if s["samples"]]
    return _util.ok({"series": series, "truncated": truncated}, args).to_mcp()


HANDLERS = {
    "queryAzureLogAnalytics": query_azure_log_analytics_handler,
    "queryAzureResourceGraph": query_azure_resource_graph_handler,
    "queryAzureMonitorMetrics": query_azure_monitor_metrics_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
