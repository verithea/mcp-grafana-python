"""Домен cloudwatch_logs: CloudWatch Logs через Grafana (issue #11)."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddCloudWatchLogsTools"
MODULE = "cloud_watch_logs"
TOOL_COUNT = 3
GO_LOCATIONS = ()
DS_TYPE = "cloudwatch"
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000
QUERY_TIMEOUT = 30.0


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
        ctx, "GET", f"/api/datasources/uid/{quote(uid, safe='')}/resources/{name}",
        params={k: v for k, v in params.items() if v not in (None, "")},
        args=args, what=f"cloudwatch {name}")
    return _util.json_body(resp)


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


def _names(items: Any, *, arn: bool = False) -> list[str]:
    out = []
    for item in items if isinstance(items, list) else []:
        value = (item or {}).get("value") or {}
        out.append(str(value.get("arn") if arn else value.get("name") or "").removesuffix(":*"))
    return out


def list_cloudwatch_log_groups_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudWatchLogGroups``: имена (или ARN при accountId)."""
    uid = _backend(args, ctx)
    items = _resource(ctx, args, uid, "log-groups", {
        "region": args.get("region"), "logGroupNamePrefix": args.get("prefix"),
        "accountId": args.get("accountId")})
    names = _names(items, arn=bool(args.get("accountId")))[:50]
    return _util.ok(names, args).to_mcp()


def list_cloudwatch_log_group_fields_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listCloudWatchLogGroupFields``: поля группы."""
    uid = _backend(args, ctx)
    items = _resource(ctx, args, uid, "log-group-fields", {
        "region": args.get("region"), "logGroupName": args.get("logGroupName")})
    return _util.ok(_names(items), args).to_mcp()


def _frames(response: dict[str, Any]) -> list[dict[str, Any]]:
    results = response.get("results") or {}
    reply = results.get("A") or {}
    if reply.get("error"):
        raise _util.ToolError(f"query error: {reply['error']}")
    return reply.get("frames") or []


def _field_values(frame: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    fields = (frame.get("schema") or {}).get("fields") or []
    values = (frame.get("data") or {}).get("values") or []
    return [str(f.get("name") or "") for f in fields], values


def _query_id(frames: list[dict[str, Any]]) -> str:
    for frame in frames:
        names, values = _field_values(frame)
        if "queryId" in names and values:
            idx = names.index("queryId")
            if idx < len(values) and values[idx]:
                return str(values[idx][0])
    return ""


def _status(frames: list[dict[str, Any]]) -> str:
    for frame in frames:
        custom = ((frame.get("meta") or {}).get("custom")) or {}
        if isinstance(custom, dict) and custom.get("Status"):
            return str(custom["Status"])
    return ""


def _log_groups_field(groups: list[str]) -> tuple[str, Any]:
    arns = sum(1 for g in groups if g.startswith("arn:"))
    if arns == 0:
        return "logGroupNames", groups
    if arns != len(groups):
        raise _util.ToolError("logGroups must be either all names or all ARNs")
    selection = []
    for arn in groups:
        clean = arn.removesuffix(":*")
        name = clean.split(":log-group:", 1)[1] if ":log-group:" in clean else clean
        selection.append({"arn": clean, "name": name})
    return "logGroups", selection


def _query_payload(uid: str, args: dict[str, Any], from_: datetime, to: datetime,
                   limit: int, field: str, groups: Any, subtype: str,
                   query_id: str = "") -> dict[str, Any]:
    query: dict[str, Any] = {
        "datasource": {"uid": uid, "type": DS_TYPE},
        "refId": "A", "type": "logAction", "subtype": subtype,
        "queryMode": "Logs", "region": args.get("region"),
        "queryString": args.get("queryString"), field: groups,
        "limit": limit, "id": "", "intervalMs": 1, "maxDataPoints": 1,
    }
    if subtype == "GetQueryResults":
        for key in ("queryString", field, "maxDataPoints", "limit"):
            query.pop(key, None)
        query["queryId"] = query_id
    return {"queries": [query], "from": str(int(from_.timestamp() * 1000)),
            "to": str(int(to.timestamp() * 1000))}


def query_cloudwatch_logs_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryCloudWatchLogs``: StartQuery + GetQueryResults polling."""
    uid = _backend(args, ctx)
    groups = args.get("logGroups") or []
    if not groups:
        raise _util.ToolError("at least one log group is required")
    from_, to = _time_range(args.get("start"), args.get("end"))
    limit = min(int(args.get("limit") or 0) or DEFAULT_LIMIT, MAX_LIMIT)
    field, selection = _log_groups_field([str(g) for g in groups])
    start_payload = _query_payload(uid, args, from_, to, limit, field, selection,
                                   "StartQuery")
    started = sql._ds_query(ctx, args, from_, to, start_payload["queries"][0])
    frames = _frames(started)
    query_id = _query_id(frames)
    if not query_id:
        raise _util.ToolError("no queryId found in StartQuery response")
    deadline = time.monotonic() + QUERY_TIMEOUT
    interval = 0.2
    while True:
        result_payload = _query_payload(uid, args, from_, to, limit, field, selection,
                                        "GetQueryResults", query_id)
        result = sql._ds_query(ctx, args, from_, to, result_payload["queries"][0])
        frames = _frames(result)
        status = _status(frames)
        if status == "Complete":
            break
        if status not in ("Running", "Scheduled", ""):
            raise _util.ToolError(f"CloudWatch Logs query finished with status {status}")
        if time.monotonic() >= deadline:
            raise _util.ToolError(f"CloudWatch Logs query timed out after {QUERY_TIMEOUT}s")
        time.sleep(interval)
        interval = min(interval * 2, 2.0)
    logs: list[dict[str, str]] = []
    total = 0
    for frame in frames:
        names, values = _field_values(frame)
        length = max((len(v) for v in values if isinstance(v, list)), default=0)
        total += length
        for i in range(length):
            if len(logs) >= limit:
                break
            row = {}
            for idx, name in enumerate(names):
                if name == "@ptr" or name.endswith("__grafana_internal__"):
                    continue
                vals = values[idx] if idx < len(values) else []
                row[name] = "" if i >= len(vals) or vals[i] is None else str(vals[i])
            logs.append(row)
    return _util.ok({"logs": logs, "totalFound": total, "status": status}, args).to_mcp()


HANDLERS = {
    "queryCloudWatchLogs": query_cloudwatch_logs_handler,
    "listCloudWatchLogGroups": list_cloudwatch_log_groups_handler,
    "listCloudWatchLogGroupFields": list_cloudwatch_log_group_fields_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
