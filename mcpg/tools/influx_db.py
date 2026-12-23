"""Домен influxdb: один инструмент query_influxdb (issue #11)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddInfluxDBTools"
MODULE = "influx_db"
TOOL_COUNT = 1
GO_LOCATIONS = ()
DS_TYPE = "influxdb"
DEFAULT_MAX_POINTS = 1000


def _backend(args: dict[str, Any], ctx: ToolContext) -> tuple[str, dict[str, Any]]:
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype != DS_TYPE:
        raise _util.ToolError(f"datasource {uid} is of type {dtype}, not {DS_TYPE}")
    json_data = ds.get("jsonData") or {}
    return uid, json_data if isinstance(json_data, dict) else {}


def _dialect(requested: Any, json_data: dict[str, Any]) -> str:
    value = str(requested or "").strip().lower()
    if value:
        if value not in ("influxql", "flux"):
            raise _util.ToolError(f"unsupported dialect {value!r}: must be one of influxql, flux")
        return value
    version = str(json_data.get("version") or "").lower()
    return "flux" if version == "flux" else "influxql"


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


def query_influxdb_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryInfluxDB``: rawQuery через /api/ds/query."""
    query = str(args.get("query") or "")
    if not query.strip():
        raise _util.ToolError("query is required")
    uid, json_data = _backend(args, ctx)
    dialect = _dialect(args.get("dialect"), json_data)
    from_, to = _time_range(args.get("start"), args.get("end"))
    max_points = int(args.get("maxDataPoints") or 0) or DEFAULT_MAX_POINTS
    payload = {
        "refId": "A", "datasource": {"uid": uid, "type": DS_TYPE},
        "query": query, "rawQuery": True, "queryType": dialect,
        "maxDataPoints": max_points,
    }
    response = sql._ds_query(ctx, args, from_, to, payload)
    columns, rows = sql._frames_to_rows(response)
    result: dict[str, Any] = {"columns": columns, "rows": rows,
                              "rowCount": len(rows), "dialect": dialect}
    for reply in (response.get("results") or {}).values():
        frames = (reply or {}).get("frames") or []
        if frames:
            result["rawFrames"] = frames
            break
    if not rows:
        result["hints"] = {
            "summary": "No rows matched the query in the requested time range.",
            "possibleCauses": ["query too narrow", "no data in the time range"],
            "suggestedActions": ["widen start/end", "check the measurement/bucket"],
        }
    return _util.ok(result, args).to_mcp()


HANDLERS = {"queryInfluxDB": query_influxdb_handler}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
