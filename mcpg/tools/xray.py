"""Домен xray: AWS X-Ray datasource через /api/ds/query (issue #11)."""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddXRayTools"
MODULE = "xray"
TOOL_COUNT = 2
GO_LOCATIONS = ()
DS_TYPE = "grafana-x-ray-datasource"
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def _backend(args: dict[str, Any], ctx: ToolContext) -> str:
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype != DS_TYPE:
        raise _util.ToolError(f"datasource {uid} is of type {dtype}, not {DS_TYPE}")
    return uid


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


def _query(uid: str, query_type: str, query: str, region: str) -> dict[str, Any]:
    payload = {
        "refId": "A",
        "datasource": {"uid": uid, "type": DS_TYPE},
        "queryMode": "X-Ray",
        "queryType": query_type,
        "query": query,
    }
    if region:
        payload["region"] = region
    return payload


def _frames(ctx: ToolContext, args: dict[str, Any], uid: str,
            payload: dict[str, Any], from_: datetime, to: datetime) -> list[dict]:
    response = sql._ds_query(ctx, args, from_, to, payload)
    results = response.get("results") or {}
    reply = results.get("A") or {}
    if reply.get("error"):
        raise _util.ToolError(f"query error: {reply['error']}")
    return reply.get("frames") or []


def _rows(frame: dict[str, Any]) -> list[dict[str, Any]]:
    fields = (frame.get("schema") or {}).get("fields") or []
    values = (frame.get("data") or {}).get("values") or []
    names = [str(f.get("name") or "") for f in fields]
    length = max((len(v) for v in values if isinstance(v, list)), default=0)
    out = []
    for i in range(length):
        out.append({name: (values[idx][i] if idx < len(values) and i < len(values[idx]) else None)
                    for idx, name in enumerate(names)})
    return out


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def search_xray_traces_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``searchXRayTraces``: getTraceSummaries, newest first, limit/truncated."""
    uid = _backend(args, ctx)
    from_, to = _time_range(args.get("start"), args.get("end"))
    limit = int(args.get("limit") or 0) or DEFAULT_LIMIT
    limit = min(limit, MAX_LIMIT)
    payload = _query(uid, "getTraceSummaries", str(args.get("filterExpression") or ""),
                     str(args.get("region") or ""))
    rows: list[dict[str, Any]] = []
    for frame in _frames(ctx, args, uid, payload, from_, to):
        for row in _rows(frame):
            trace_id = str(row.get("Id") or "")
            if not trace_id:
                continue
            start = _parse_time(row.get("Start Time"))
            dur = row.get("Response Time")
            rows.append({
                "id": trace_id,
                "startTime": (start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                              if start else ""),
                "durationMs": float(dur) * 1000 if isinstance(dur, (int, float)) else 0.0,
                "method": row.get("Method") or "",
                "url": row.get("URL") or "",
                "status": int(row.get("Response") or 0),
                "_start": start or datetime.min.replace(tzinfo=timezone.utc),
            })
    rows.sort(key=lambda r: r["_start"], reverse=True)
    traces = [{k: v for k, v in r.items() if k != "_start"} for r in rows[:limit]]
    return _util.ok({"traces": traces, "truncated": len(rows) > limit}, args).to_mcp()


def _exception_message(cause: Any) -> str:
    if not cause:
        return ""
    try:
        data = json.loads(cause) if isinstance(cause, str) else cause
    except (TypeError, ValueError):
        return ""
    for exc in (data or {}).get("exceptions") or []:
        typ = str(exc.get("type") or "")
        msg = str(exc.get("message") or "")
        if typ and msg:
            return f"{typ}: {msg}"
        if msg or typ:
            return msg or typ
    return ""


def _ms(seconds: float) -> float:
    return round(seconds * 1e6) / 1e3


def _node(doc: dict[str, Any], trace_start: float,
          by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    start = float(doc.get("start_time") or 0)
    end = float(doc.get("end_time") or 0)
    node = {
        "name": doc.get("name") or "",
        "origin": doc.get("origin") or "",
        "startOffsetMs": _ms(start - trace_start),
        "durationMs": _ms(max(end - start, 0)),
        "httpStatus": int(((doc.get("http") or {}).get("response") or {}).get("status") or 0),
        "error": bool(doc.get("error")),
        "fault": bool(doc.get("fault")),
        "throttle": bool(doc.get("throttle")),
        "exception": _exception_message(doc.get("cause")),
    }
    if doc.get("id"):
        by_id[str(doc["id"])] = node
    children = [_node(sub, trace_start, by_id) for sub in doc.get("subsegments") or []]
    if children:
        node["children"] = sorted(children, key=lambda c: c["startOffsetMs"])
    return node


def get_xray_trace_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getXRayTrace``: getTrace → дерево сегментов."""
    uid = _backend(args, ctx)
    trace_id = str(args.get("traceId") or "").strip()
    if not trace_id:
        raise _util.ToolError("traceId is required")
    now = datetime.now(timezone.utc)
    payload = _query(uid, "getTrace", trace_id, str(args.get("region") or ""))
    raw = ""
    for frame in _frames(ctx, args, uid, payload, now - timedelta(hours=1), now):
        for row in _rows(frame):
            if row.get("Trace"):
                raw = str(row["Trace"])
                break
    if not raw:
        raise _util.ToolError("no trace found in the X-Ray response")
    try:
        trace = json.loads(raw)
    except ValueError as exc:
        raise _util.ToolError(f"parsing trace: {exc}") from exc
    docs = []
    for segment in trace.get("Segments") or []:
        try:
            doc = json.loads(segment.get("Document") or "{}")
        except ValueError as exc:
            raise _util.ToolError(f"parsing segment document: {exc}") from exc
        if not doc.get("inferred"):
            docs.append(doc)
    docs.sort(key=lambda d: float(d.get("start_time") or 0))
    if not docs:
        return _util.ok({"traceId": trace.get("Id") or trace_id,
                         "segments": []}, args).to_mcp()
    trace_start = float(docs[0].get("start_time") or 0)
    by_id: dict[str, dict[str, Any]] = {}
    nodes = [(doc, _node(doc, trace_start, by_id)) for doc in docs]
    roots = []
    for doc, node in nodes:
        parent = by_id.get(str(doc.get("parent_id") or ""))
        if parent is not None and parent is not node:
            parent.setdefault("children", []).append(node)
            parent["children"].sort(key=lambda c: c["startOffsetMs"])
        else:
            roots.append(node)
    roots.sort(key=lambda n: n["startOffsetMs"])
    return _util.ok({
        "traceId": trace.get("Id") or trace_id,
        "startTime": datetime.fromtimestamp(trace_start, tz=timezone.utc)
        .isoformat().replace("+00:00", "Z"),
        "durationMs": _ms(float(trace.get("Duration") or 0)),
        "segments": roots,
    }, args).to_mcp()


HANDLERS = {
    "searchXRayTraces": search_xray_traces_handler,
    "getXRayTrace": get_xray_trace_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
