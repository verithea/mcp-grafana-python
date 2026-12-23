"""Домен run_panel_query: выполнение запроса панели дашборда (issue #11)."""
from __future__ import annotations

import copy
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from ..core.context import ToolContext
from . import _util
from . import sql

DOMAIN_GO = "AddRunPanelQueryTools"
MODULE = "run_panel_query"
TOOL_COUNT = 1
GO_LOCATIONS = ()
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::[^}]*)?\}|\$([A-Za-z_][A-Za-z0-9_]*)|\[\[([A-Za-z_][A-Za-z0-9_]*)\]\]")


def _interpolate(value: Any, variables: dict[str, str]) -> Any:
    if isinstance(value, str):
        return _VAR.sub(lambda m: variables.get(m.group(1) or m.group(2) or m.group(3), m.group(0)), value)
    if isinstance(value, list):
        return [_interpolate(v, variables) for v in value]
    if isinstance(value, dict):
        return {k: _interpolate(v, variables) for k, v in value.items()}
    return value


def _dashboard_variables(db: dict[str, Any], overrides: dict[str, str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for item in ((db.get("templating") or {}).get("list") or []):
        if not isinstance(item, dict) or not item.get("name"):
            continue
        current = item.get("current") or {}
        value = current.get("value") if current.get("value") is not None else current.get("text")
        if isinstance(value, list):
            value = ",".join(str(v) for v in value)
        values[str(item["name"])] = "" if value is None else str(value)
    values.update({str(k): str(v) for k, v in (overrides or {}).items()})
    return values


def _find_panel(panels: list[dict[str, Any]], panel_id: int) -> dict[str, Any] | None:
    for panel in panels or []:
        if not isinstance(panel, dict):
            continue
        if panel.get("id") == panel_id:
            return panel
        for key in ("panels", "rows"):
            child = panel.get(key)
            nested = [p for row in child for p in (row.get("panels") or [])] if key == "rows" and isinstance(child, list) else child
            found = _find_panel(nested if isinstance(nested, list) else [], panel_id)
            if found:
                return found
    return None


def _datasource(target: dict[str, Any], panel: dict[str, Any],
                args: dict[str, Any]) -> tuple[str, str]:
    if args.get("datasourceUid"):
        return str(args["datasourceUid"]), str(args.get("datasourceType") or "")
    for source in (target.get("datasource"), panel.get("datasource")):
        if isinstance(source, dict):
            return str(source.get("uid") or ""), str(source.get("type") or "")
        if isinstance(source, str) and source:
            return source, ""
        if isinstance(source, dict) and source.get("type"):
            return "", str(source["type"])
    return "", str(args.get("datasourceType") or "")


def _time_range(start: Any, end: Any) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    to = _util.parse_time_param(str(end), is_end=True) if str(end or "").strip() else now
    from_ = (_util.parse_time_param(str(start), is_end=False)
             if str(start or "").strip() else now - timedelta(hours=1))
    if to is None:
        to = now
    if from_ is None:
        from_ = now - timedelta(hours=1)
    return from_, to


def run_panel_query_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``runPanelQuery``: панели дашборда → /api/ds/query."""
    panel_ids = args.get("panelIds") or []
    if not panel_ids:
        raise _util.ToolError("panelIds is required and must not be empty")
    dashboard_uid = str(args.get("dashboardUid") or "").strip()
    if not dashboard_uid:
        raise _util.ToolError("dashboardUid is required")
    resp = _util.grafana_request(
        ctx, "GET", f"/api/dashboards/uid/{quote(dashboard_uid, safe='')}",
        args=args, what="fetching dashboard")
    payload = _util.json_body(resp) or {}
    db = payload.get("dashboard") or {}
    if not isinstance(db, dict):
        raise _util.ToolError("dashboard is not a JSON object")
    variables = _dashboard_variables(db, args.get("variables") or {})
    start = str(args.get("start") or "now-1h")
    end = str(args.get("end") or "now")
    from_, to = _time_range(start, end)
    query_index = int(args.get("queryIndex") or 0)
    results: dict[str, Any] = {}
    errors: dict[str, Any] = {}
    for raw_id in panel_ids:
        try:
            panel_id = int(raw_id)
            panel = _find_panel(db.get("panels") or [], panel_id)
            if panel is None:
                raise _util.ToolError(f"panel {panel_id} not found")
            targets = panel.get("targets") or []
            if query_index >= len(targets):
                raise _util.ToolError(
                    f"panel {panel_id}: queryIndex {query_index} out of range")
            target = copy.deepcopy(targets[query_index])
            target = _interpolate(target, variables)
            uid, ds_type = _datasource(target, panel, args)
            if not ds_type and uid:
                ds = _util.datasource(uid, ctx, args)
                ds_type = str(ds.get("type") or "")
            if not uid:
                raise _util.ToolError(f"panel {panel_id}: datasource UID is missing")
            target["refId"] = "A"
            target["datasource"] = {"uid": uid, "type": ds_type}
            response = sql._ds_query(ctx, args, from_, to, target)
            reply = (response.get("results") or {}).get("A") or {}
            if reply.get("error"):
                raise _util.ToolError(f"panel {panel_id}: {reply['error']}")
            columns, rows = sql._frames_to_rows(response)
            results[str(panel_id)] = {
                "panelId": panel_id,
                "panelTitle": panel.get("title") or "",
                "datasourceType": ds_type, "datasourceUid": uid,
                "query": target.get("expr") or target.get("query") or target.get("rawSql") or "",
                "results": {"columns": columns, "rows": rows,
                            "frames": reply.get("frames") or []},
            }
        except _util.ToolError as exc:
            errors[str(raw_id)] = str(exc)
    out: dict[str, Any] = {"dashboardUid": dashboard_uid, "results": results,
                           "timeRange": {"start": start, "end": end}}
    if errors:
        out["errors"] = errors
    return _util.ok(out, args).to_mcp()


HANDLERS = {"runPanelQuery": run_panel_query_handler}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
