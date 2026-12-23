"""Домен cloud_watch: CloudWatch metrics через Grafana (issue #11)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddCloudWatchTools"
MODULE = "cloud_watch"
TOOL_COUNT = 5
GO_LOCATIONS = ()
DS_TYPE = "cloudwatch"
DEFAULT_PERIOD = 300
HINTS = [
    "No data found. Possible reasons:",
    "- Namespace may not exist - use list_cloudwatch_namespaces to discover available namespaces",
    "- Metric name may be incorrect - use list_cloudwatch_metrics to find valid metrics",
    "- Dimensions may not match - use list_cloudwatch_dimensions to check valid dimension keys, then list_cloudwatch_dimension_values to check valid values",
    "- Region may be incorrect - check if metrics exist in the specified region",
    "- Time range may have no data - try extending with start=\"now-6h\"",
]


def _backend(args: dict[str, Any], ctx: ToolContext) -> str:
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype != DS_TYPE:
        raise _util.ToolError(f"datasource {uid} is of type {dtype}, not {DS_TYPE}")
    return uid


def _resource(ctx: ToolContext, args: dict[str, Any], uid: str, name: str,
              params: dict[str, Any]) -> Any:
    resp = _util.grafana_request(
        ctx, "GET", f"/api/datasources/uid/{uid}/resources/{name}",
        params={k: v for k, v in params.items() if v not in (None, "")},
        args=args, what=f"cloudwatch {name}")
    return _util.json_body(resp)


def _values(items: Any, *, metric: bool = False) -> list[str]:
    out = []
    for item in items if isinstance(items, list) else []:
        if metric:
            out.append(str(((item or {}).get("value") or {}).get("name") or ""))
        else:
            out.append(str((item or {}).get("value") or ""))
    return [v for v in out if v]


def _time_range(start: Any, end: Any) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    to = _util.parse_time_param(str(end), is_end=True) if str(end or "").strip() else now
    from_ = (_util.parse_time_param(str(start), is_end=False)
             if str(start or "").strip() else now - timedelta(hours=1))
    if to is None:
        to = now
    if from_ is None:
        from_ = now - timedelta(hours=1)
    if not to > from_:
        raise _util.ToolError("end time must be after start time")
    return from_, to


def list_cloudwatch_namespaces_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudWatchNamespaces``."""
    uid = _backend(args, ctx)
    items = _resource(ctx, args, uid, "namespaces", {
        "region": args.get("region"), "accountId": args.get("accountId")})
    return _util.ok(_values(items), args).to_mcp()


def list_cloudwatch_metrics_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudWatchMetrics``."""
    uid = _backend(args, ctx)
    items = _resource(ctx, args, uid, "metrics", {
        "namespace": args.get("namespace"), "region": args.get("region"),
        "accountId": args.get("accountId")})
    return _util.ok(_values(items, metric=True), args).to_mcp()


def list_cloudwatch_dimensions_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudWatchDimensions``."""
    uid = _backend(args, ctx)
    items = _resource(ctx, args, uid, "dimension-keys", {
        "namespace": args.get("namespace"), "metricName": args.get("metricName"),
        "region": args.get("region"), "accountId": args.get("accountId")})
    return _util.ok(_values(items), args).to_mcp()


def list_cloudwatch_dimension_values_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudWatchDimensionValues``."""
    uid = _backend(args, ctx)
    items = _resource(ctx, args, uid, "dimension-values", {
        "namespace": args.get("namespace"), "metricName": args.get("metricName"),
        "dimensionKey": args.get("dimensionKey"), "region": args.get("region"),
        "accountId": args.get("accountId")})
    return _util.ok(_values(items), args).to_mcp()


def _series(frame: dict[str, Any], default_label: str) -> dict[str, Any] | None:
    fields = (frame.get("schema") or {}).get("fields") or []
    values = (frame.get("data") or {}).get("values") or []
    time_idx = next((i for i, f in enumerate(fields)
                     if str(f.get("type") or "") in ("time", "nullable")), -1)
    num_idx = next((i for i, f in enumerate(fields)
                    if str(f.get("type") or "") in ("number", "int64", "float64")), -1)
    if time_idx < 0 or num_idx < 0:
        return None
    field = fields[num_idx]
    label = str((frame.get("name") or "")
                or ((field.get("config") or {}).get("displayNameFromDS") or "")
                or default_label)
    timestamps: list[int] = []
    points: list[float] = []
    times = values[time_idx] if time_idx < len(values) else []
    vals = values[num_idx] if num_idx < len(values) else []
    for i in range(min(len(times), len(vals))):
        ts = times[i]
        if isinstance(ts, (int, float)):
            ts_ms = int(ts)
        elif isinstance(ts, str):
            try:
                ts_ms = int(datetime.fromisoformat(
                    ts.replace("Z", "+00:00")).timestamp() * 1000)
            except ValueError:
                continue
        else:
            continue
        value = vals[i]
        if not isinstance(value, (int, float)):
            continue
        timestamps.append(ts_ms)
        points.append(float(value))
    if not points:
        return None
    return {"label": label, "timestamps": timestamps, "values": points,
            "statistics": {"sum": sum(points), "min": min(points), "max": max(points),
                           "avg": sum(points) / len(points), "count": float(len(points))}}


def query_cloudwatch_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryCloudWatch``: timeSeriesQuery через /api/ds/query."""
    uid = _backend(args, ctx)
    from_, to = _time_range(args.get("start"), args.get("end"))
    dimensions = {str(k): [str(v)] for k, v in (args.get("dimensions") or {}).items()}
    statistic = str(args.get("statistic") or "") or "Average"
    period = int(args.get("period") or 0) or DEFAULT_PERIOD
    query = {
        "datasource": {"uid": uid, "type": DS_TYPE},
        "refId": "A", "type": "timeSeriesQuery",
        "namespace": args.get("namespace"), "metricName": args.get("metricName"),
        "dimensions": dimensions, "statistic": statistic,
        "period": str(period), "region": args.get("region") or "default",
        "matchExact": True,
    }
    if args.get("accountId"):
        query["accountId"] = args["accountId"]
    response = sql._ds_query(ctx, args, from_, to, query)
    series = []
    points = 0
    for ref_id, reply in (response.get("results") or {}).items():
        if isinstance(reply, dict) and reply.get("error"):
            raise _util.ToolError(f"query error (refId={ref_id}): {reply['error']}")
        for frame in (reply or {}).get("frames") or []:
            item = _series(frame, f"{args.get('namespace')} - {args.get('metricName')}")
            if item:
                points += len(item["values"])
                series.append(item)
    payload: dict[str, Any] = {"series": series}
    if points == 0:
        payload["hints"] = list(HINTS)
    return _util.ok(payload, args).to_mcp()


HANDLERS = {
    "queryCloudWatch": query_cloudwatch_handler,
    "listCloudWatchNamespaces": list_cloudwatch_namespaces_handler,
    "listCloudWatchMetrics": list_cloudwatch_metrics_handler,
    "listCloudWatchDimensions": list_cloudwatch_dimensions_handler,
    "listCloudWatchDimensionValues": list_cloudwatch_dimension_values_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
