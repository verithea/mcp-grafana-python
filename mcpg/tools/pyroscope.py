"""Домен pyroscope: Connect RPC к datasource-proxy + render + /api/ds/query."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddPyroscopeTools"
MODULE = "pyroscope"
TOOL_COUNT = 4
GO_LOCATIONS = ()
DS_TYPE = "grafana-pyroscope-datasource"
DEFAULT_STEP = 15.0
DEFAULT_NODES = 100
_CONNECT = "/api/datasources/proxy/uid/{uid}/querier.v1.QuerierService/{method}"
_DOT_CLEAN = re.compile(
    r'(?m)(fontsize=\d+ )|(id="node\d+" )|(labeltooltip=".*?\)" )|'
    r'(tooltip=".*?\)" )|(N\d+ -> N\d+).*|(shape=box )|'
    r'(fillcolor="#\w{6}")|(color="#\w{6}" )')


def _backend(args: dict[str, Any], ctx: ToolContext) -> str:
    uid = str(args.get("data_source_uid") or "").strip()
    if not uid:
        raise _util.ToolError("data_source_uid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if not dtype.startswith("grafana-pyroscope-datasource") and dtype != DS_TYPE:
        raise _util.ToolError(f"datasource {uid} is of type {dtype}, not {DS_TYPE}")
    return uid


def _matchers(value: Any) -> str:
    text = str(value or "").strip() or "{}"
    return text if text.startswith("{") and text.endswith("}") else "{" + text + "}"


def _range(start: Any, end: Any) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    to = _util.parse_time_param(str(end), is_end=True) if str(end or "").strip() else now
    from_ = (_util.parse_time_param(str(start), is_end=False)
             if str(start or "").strip() else now - timedelta(hours=1))
    if to is None:
        to = now
    if from_ is None:
        from_ = now - timedelta(hours=1)
    if from_ >= to:
        raise _util.ToolError(
            f"start timestamp {from_.isoformat()} must be strictly before end timestamp "
            f"{to.isoformat()}")
    return from_, to


def _connect(ctx: ToolContext, args: dict[str, Any], uid: str, method: str,
             payload: dict[str, Any]) -> dict[str, Any]:
    resp = _util.grafana_request(
        ctx, "POST", _CONNECT.format(uid=quote(uid, safe=""), method=method),
        json_payload=payload, args=args, what=f"pyroscope {method}",
        extra_headers={"Connect-Protocol-Version": "1",
                       "Content-Type": "application/json"})
    data = _util.json_body(resp)
    if not isinstance(data, dict):
        raise _util.ToolError(f"pyroscope {method}: unexpected response")
    return data


def _times_ms(from_: datetime, to: datetime) -> dict[str, int]:
    return {"start": int(from_.timestamp() * 1000), "end": int(to.timestamp() * 1000)}


def list_pyroscope_label_names_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listPyroscopeLabelNames``."""
    uid = _backend(args, ctx)
    from_, to = _range(args.get("start_rfc_3339"), args.get("end_rfc_3339"))
    payload = {"matchers": [_matchers(args.get("matchers"))], **_times_ms(from_, to)}
    data = _connect(ctx, args, uid, "LabelNames", payload)
    return _util.ok(data.get("names") or [], args).to_mcp()


def list_pyroscope_label_values_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listPyroscopeLabelValues``."""
    uid = _backend(args, ctx)
    name = str(args.get("name") or "").strip()
    if not name:
        raise _util.ToolError("name is required")
    from_, to = _range(args.get("start_rfc_3339"), args.get("end_rfc_3339"))
    payload = {"name": name, "matchers": [_matchers(args.get("matchers"))],
               **_times_ms(from_, to)}
    data = _connect(ctx, args, uid, "LabelValues", payload)
    return _util.ok(data.get("names") or [], args).to_mcp()


def list_pyroscope_profile_types_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listPyroscopeProfileTypes``."""
    uid = _backend(args, ctx)
    from_, to = _range(args.get("start_rfc_3339"), args.get("end_rfc_3339"))
    data = _connect(ctx, args, uid, "ProfileTypes", _times_ms(from_, to))
    types = data.get("profileTypes") or data.get("names") or []
    ids = []
    for item in types:
        if isinstance(item, dict):
            ids.append(str(item.get("id") or item.get("ID") or ""))
        else:
            ids.append(str(item))
    return _util.ok([i for i in ids if i], args).to_mcp()


def _frames_to_series(frames: list[dict[str, Any]], from_: datetime,
                      to: datetime, step: float) -> dict[str, Any]:
    series = []
    min_gap_ms = 0.0
    for frame in frames:
        if str(frame.get("name") or "") != "series":
            continue
        fields = (frame.get("schema") or {}).get("fields") or []
        values = (frame.get("data") or {}).get("values") or []
        time_idx = next((i for i, f in enumerate(fields)
                         if str(f.get("type") or "") == "time"), -1)
        value_idx = next((i for i, f in enumerate(fields)
                          if str(f.get("type") or "") == "number"), -1)
        if time_idx < 0 or value_idx < 0:
            continue
        points = []
        times = values[time_idx] if time_idx < len(values) else []
        vals = values[value_idx] if value_idx < len(values) else []
        for i in range(min(len(times), len(vals))):
            ts = times[i]
            if isinstance(ts, str):
                try:
                    ts = int(datetime.fromisoformat(ts.replace("Z", "+00:00"))
                             .timestamp() * 1000)
                except ValueError:
                    continue
            if not isinstance(ts, (int, float)) or not isinstance(vals[i], (int, float)):
                continue
            if points:
                gap = ts - points[-1][0]
                if gap > 0 and (min_gap_ms == 0 or gap < min_gap_ms):
                    min_gap_ms = gap
            points.append([int(ts), float(vals[i])])
        if not points:
            continue
        field = fields[value_idx]
        labels = dict(field.get("labels") or {})
        unit = str(((field.get("config") or {}).get("unit")) or "")
        series.append({"labels": labels, "points": points,
                       **({"unit": unit} if unit else {})})
    return {"series": series,
            "time_range": {"from": from_.isoformat().replace("+00:00", "Z"),
                           "to": to.isoformat().replace("+00:00", "Z")},
            "step_seconds": (min_gap_ms / 1000 if min_gap_ms else step)}


def _metrics(ctx: ToolContext, args: dict[str, Any], uid: str,
             from_: datetime, to: datetime, step: float) -> dict[str, Any]:
    query = {
        "refId": "A", "datasource": {"uid": uid, "type": DS_TYPE},
        "queryType": "metrics", "profileTypeId": args.get("profile_type"),
        "labelSelector": _matchers(args.get("matchers")),
        "groupBy": list(args.get("group_by") or []),
        "intervalMs": int(round(step * 1000)),
        "maxDataPoints": int(math.ceil((to - from_).total_seconds() / step)) + 1,
    }
    response = sql._ds_query(ctx, args, from_, to, query)
    reply = (response.get("results") or {}).get("A") or {}
    if reply.get("error"):
        raise _util.ToolError(f"pyroscope metrics: {reply['error']}")
    return _frames_to_series(reply.get("frames") or [], from_, to, step)


def _render(ctx: ToolContext, args: dict[str, Any], uid: str, params: dict[str, Any]) -> str:
    resp = _util.grafana_request(
        ctx, "GET", f"/api/datasources/proxy/uid/{quote(uid, safe='')}/pyroscope/render",
        params=params, args=args, what="pyroscope render")
    body = resp.body.decode("utf-8", "replace")
    if not body:
        raise _util.ToolError("pyroscope API returned an empty response")
    return body


def _table_from_flamebearer(data: dict[str, Any], max_nodes: int) -> str:
    flame = data.get("flamebearer") or {}
    names = flame.get("names") or []
    levels = flame.get("levels") or []
    rows: dict[str, dict[str, float]] = {}
    for level in levels:
        for i in range(0, len(level) - 3, 4):
            total = float(level[i + 1] or 0)
            self_ = float(level[i + 2] or 0)
            idx = int(level[i + 3] or 0)
            name = str(names[idx]) if 0 <= idx < len(names) else f"<{idx}>"
            row = rows.setdefault(name, {"flat": 0.0, "cum": 0.0})
            row["flat"] += self_
            row["cum"] = max(row["cum"], total)
    ordered = sorted(rows.items(), key=lambda kv: kv[1]["flat"], reverse=True)[:max_nodes]
    lines = ["# Profile (flat / cumulative / function)"]
    for name, row in ordered:
        lines.append(f"{row['flat']:.0f}\t{row['cum']:.0f}\t{name}")
    return "\n".join(lines)


def query_pyroscope_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryPyroscope``: profile (table/dot) и/или metrics."""
    uid = _backend(args, ctx)
    query_type = str(args.get("query_type") or "both").lower()
    if query_type not in ("profile", "metrics", "both"):
        raise _util.ToolError(
            f"invalid query_type {args.get('query_type')!r}: must be "
            f"\"profile\", \"metrics\", or \"both\"")
    fmt = str(args.get("format") or "table").lower()
    if fmt not in ("table", "dot"):
        raise _util.ToolError(
            f"invalid format {args.get('format')!r}: must be \"table\" or \"dot\"")
    depth = int(args.get("max_node_depth") or 0)
    if depth < 0:
        raise _util.ToolError("max_node_depth must not be negative")
    max_nodes = depth or DEFAULT_NODES
    from_, to = _range(args.get("start_rfc_3339"), args.get("end_rfc_3339"))
    matchers = _matchers(args.get("matchers"))
    result: dict[str, Any] = {"query_type": query_type}
    want_profile = query_type in ("profile", "both")
    want_metrics = query_type in ("metrics", "both")
    if want_profile:
        try:
            if fmt == "dot":
                raw = _render(ctx, args, uid, {
                    "query": f"{args.get('profile_type')}{matchers}",
                    "from": int(from_.timestamp() * 1000),
                    "until": int(to.timestamp() * 1000),
                    "format": "dot", "max-nodes": max_nodes})
                result["profile"] = _DOT_CLEAN.sub(
                    lambda m: m.group(0) if re.match(r"^N\d+ -> N\d+", m.group(0)) else "",
                    raw)
            else:
                raw = _render(ctx, args, uid, {
                    "query": f"{args.get('profile_type')}{matchers}",
                    "from": int(from_.timestamp() * 1000),
                    "until": int(to.timestamp() * 1000),
                    "format": "flamebearer", "max-nodes": max_nodes})
                result["profile"] = _table_from_flamebearer(json.loads(raw), max_nodes)
        except _util.ToolError as exc:
            if query_type == "profile":
                raise
            result["profile"] = {"error": str(exc)}
    if want_metrics:
        step = float(args.get("step") or 0)
        if step <= 0:
            step = max((to - from_).total_seconds() / 50.0, DEFAULT_STEP)
        try:
            result["metrics"] = _metrics(ctx, args, uid, from_, to, step)
        except _util.ToolError as exc:
            if query_type == "metrics":
                raise
            result["metrics"] = {"error": str(exc)}
    if query_type == "both" and isinstance(result.get("profile"), dict) \
            and isinstance(result.get("metrics"), dict):
        raise _util.ToolError("both queries failed")
    return _util.ok(result, args).to_mcp()


HANDLERS = {
    "listPyroscopeLabelNames": list_pyroscope_label_names_handler,
    "listPyroscopeLabelValues": list_pyroscope_label_values_handler,
    "listPyroscopeProfileTypes": list_pyroscope_profile_types_handler,
    "queryPyroscope": query_pyroscope_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
