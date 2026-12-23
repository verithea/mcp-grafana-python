"""Домен cloud_logging: Google Cloud Logging через Grafana (issue #11)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddCloudLoggingTools"
MODULE = "cloud_logging"
TOOL_COUNT = 4
GO_LOCATIONS = ()
DS_TYPE = "googlecloud-logging-datasource"
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000


def _backend(args: dict[str, Any], ctx: ToolContext) -> str:
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype != DS_TYPE:
        raise _util.ToolError(f"datasource {uid} is of type {dtype}, not {DS_TYPE}")
    return uid


def _resource(ctx: ToolContext, args: dict[str, Any], uid: str, path: str,
              params: dict[str, Any]) -> list[str]:
    resp = _util.grafana_request(
        ctx, "GET", f"/api/datasources/uid/{quote(uid, safe='')}/resources{path}",
        params={k: v for k, v in params.items() if v not in (None, "")},
        args=args, what=f"cloud logging {path}")
    data = _util.json_body(resp)
    if not isinstance(data, list):
        raise _util.ToolError(f"cloud logging {path}: expected a string array")
    return [str(item) for item in data if str(item).strip()]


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


def list_cloud_logging_projects_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudLoggingProjects``."""
    uid = _backend(args, ctx)
    items = _resource(ctx, args, uid, "/projects", {"query": args.get("query")})
    return _util.ok(items[:100], args).to_mcp()


def list_cloud_logging_buckets_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudLoggingBuckets``."""
    uid = _backend(args, ctx)
    project = str(args.get("projectId") or "").strip()
    if not project:
        raise _util.ToolError("projectId is required")
    return _util.ok(_resource(ctx, args, uid, "/logbuckets", {"ProjectId": project}),
                    args).to_mcp()


def list_cloud_logging_views_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudLoggingViews``."""
    uid = _backend(args, ctx)
    project = str(args.get("projectId") or "").strip()
    bucket = str(args.get("bucketId") or "").strip()
    if not project:
        raise _util.ToolError("projectId is required")
    if not bucket:
        raise _util.ToolError("bucketId is required")
    return _util.ok(_resource(ctx, args, uid, "/logviews",
                              {"ProjectId": project, "BucketId": bucket}),
                    args).to_mcp()


def _cell(field: dict[str, Any] | None, values: list, idx: int) -> Any:
    if field is None:
        return None
    try:
        pos = values.index(field.get("_idx"))
    except ValueError:
        return None
    arr = values[pos] if pos < len(values) else []
    return arr[idx] if idx < len(arr) else None


def _value(fields: list[dict[str, Any]], values: list[list[Any]], name: str,
           row: int) -> Any:
    for i, field in enumerate(fields):
        if str(field.get("name") or "").lower() == name:
            arr = values[i] if i < len(values) else []
            return arr[row] if row < len(arr) else None
    return None


def query_cloud_logging_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryCloudLogging``: /api/ds/query + нормализация entries."""
    uid = _backend(args, ctx)
    project = str(args.get("projectId") or "").strip()
    if not project:
        raise _util.ToolError("projectId is required")
    if args.get("viewId") and not args.get("bucketId"):
        raise _util.ToolError("viewId requires bucketId")
    from_, to = _time_range(args.get("start"), args.get("end"))
    limit = min(int(args.get("limit") or 0) or DEFAULT_LIMIT, MAX_LIMIT)
    query = {
        "refId": "A", "datasource": {"uid": uid, "type": DS_TYPE},
        "queryText": args.get("filter"), "projectId": project,
        "bucketId": args.get("bucketId"), "viewId": args.get("viewId"),
        "maxDataPoints": limit + 1,
    }
    response = sql._ds_query(ctx, args, from_, to, query)
    entries = []
    for ref_id, reply in (response.get("results") or {}).items():
        if isinstance(reply, dict) and reply.get("error"):
            raise _util.ToolError(f"query error (refId={ref_id}): {reply['error']}")
        for frame in (reply or {}).get("frames") or []:
            fields = (frame.get("schema") or {}).get("fields") or []
            values = (frame.get("data") or {}).get("values") or []
            names = {str(f.get("name") or "").lower() for f in fields}
            if (("time" in names or "content" in names)
                    and "timestamp" not in names and "body" not in names):
                raise _util.ToolError(
                    "the Google Cloud Logging datasource plugin returned the pre-1.8.0 "
                    "frame layout (fields time/content); upgrade the plugin")
            length = max((len(v) for v in values if isinstance(v, list)), default=0)
            for row in range(length):
                ts = _value(fields, values, "timestamp", row)
                if isinstance(ts, (int, float)):
                    ts_text = datetime.fromtimestamp(ts / 1000, tz=timezone.utc) \
                        .isoformat().replace("+00:00", "Z")
                else:
                    ts_text = str(ts or "")
                labels = _value(fields, values, "labels", row)
                if isinstance(labels, str):
                    try:
                        labels = json.loads(labels)
                    except ValueError:
                        labels = None
                entries.append({
                    "timestamp": ts_text,
                    "severity": str(_value(fields, values, "severity", row) or ""),
                    "body": str(_value(fields, values, "body", row) or ""),
                    "id": str(_value(fields, values, "id", row) or ""),
                    "traceId": str(_value(fields, values, "traceid", row) or ""),
                    "labels": labels,
                })
    truncated = len(entries) > limit
    payload: dict[str, Any] = {"entries": entries[:limit], "entryCount": min(len(entries), limit),
                               "limit": limit, "truncated": truncated}
    if not entries:
        payload["hints"] = {
            "summary": "No log entries matched the query in the requested time range.",
            "possibleCauses": ["filter too narrow", "no data in the time range"],
            "suggestedActions": ["widen start/end", "relax the filter"],
        }
    return _util.ok(payload, args).to_mcp()


HANDLERS = {
    "queryCloudLogging": query_cloud_logging_handler,
    "listCloudLoggingProjects": list_cloud_logging_projects_handler,
    "listCloudLoggingBuckets": list_cloud_logging_buckets_handler,
    "listCloudLoggingViews": list_cloud_logging_views_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
