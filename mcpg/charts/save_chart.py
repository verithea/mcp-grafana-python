"""save_chart: core panel → dashboard (create/update), PR-2 issue #37."""
from __future__ import annotations

import copy
import re
from typing import Any

from ..core.context import ToolContext
from ..tools import _util
from .core_panel import ChartError, core_panel, core_version

SAVE_MESSAGE = "Saved a chart of the Grafana App"
PANEL_WIDTH = 12
PANEL_HEIGHT = 8
SCHEMA_VERSION = 41
_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


def _parse_version(value: str) -> tuple[int, int, int] | None:
    match = _VERSION.match(str(value or "").strip())
    return tuple(int(x) for x in match.groups()) if match else None  # type: ignore[return-value]


def _check_target(args: dict[str, Any]) -> dict[str, Any]:
    targets = [args.get("dashboardUid"), args.get("title"),
               args.get("notebookUid"), args.get("notebookTitle")]
    if sum(bool(t) for t in targets) != 1:
        raise _util.ToolError(
            "give exactly one of dashboardUid, title, notebookUid or notebookTitle")
    if args.get("folderUid") and not args.get("title"):
        raise _util.ToolError("folderUid needs title")
    return {"dashboardUid": args.get("dashboardUid"), "title": args.get("title"),
            "notebookUid": args.get("notebookUid"),
            "notebookTitle": args.get("notebookTitle"),
            "folderUid": args.get("folderUid") or ""}


def _check_version(ctx: ToolContext, args: dict[str, Any]) -> None:
    resp = _util.grafana_request(ctx, "GET", "/api/health", args=args,
                                 what="Grafana health")
    data = _util.json_body(resp) or {}
    found = str(data.get("version") or "")
    got = _parse_version(found)
    want = _parse_version(core_version())
    if got is None or want is None:
        raise _util.ToolError(
            f"the version of this Grafana is not known, so save_chart cannot check "
            f"that it draws the saved panel, which needs Grafana {core_version()} or "
            f"newer. The chart is not saved")
    if got < want:
        raise _util.ToolError(
            f"this Grafana is version {found}, and the saved panel needs Grafana "
            f"{core_version()} or newer. The chart is not saved")


def _saved_panel(chart: dict[str, Any], panel: dict[str, Any],
                 panel_id: int, y: float) -> dict[str, Any]:
    out = copy.deepcopy(panel)
    out["id"] = panel_id
    out["gridPos"] = {"x": 0, "y": y, "w": PANEL_WIDTH, "h": PANEL_HEIGHT}
    uid = str(chart.get("datasourceUid") or "")
    if uid:
        out["datasource"] = {"uid": uid}
        targets = []
        for target in chart.get("queries") or []:
            item = copy.deepcopy(target) if isinstance(target, dict) else {}
            item.setdefault("datasource", {"uid": uid})
            targets.append(item)
        out["targets"] = targets
    return out


def _write_dashboard(ctx: ToolContext, args: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    resp = _util.grafana_request(
        ctx, "POST", "/api/dashboards/db", json_payload=body, args=args,
        what="save dashboard", accept_status=(400, 401, 403, 404, 409, 412))
    if resp.status in (401, 403):
        raise _util.ToolError(
            "save-forbidden: The user does not have the permission to save to this "
            "target. The chart is not saved.")
    if resp.status in (409, 412):
        raise _util.ToolError(
            "save-conflict: The dashboard changed during the save. The chart is not "
            "saved. Save again.")
    if resp.status == 404:
        raise _util.ToolError(
            "save-not-found: The dashboard of the target does not exist. The chart is "
            "not saved.")
    if resp.status != 200:
        detail = resp.body.decode("utf-8", "replace")[:300]
        if "folder not found" in detail.lower():
            raise _util.ToolError(
                "save-not-found: The folder of the target does not exist. The chart is "
                "not saved.")
        raise _util.ToolError(f"save_chart: unexpected status {resp.status}: {detail}")
    data = _util.json_body(resp) or {}
    return data


def _collect_panels(panels: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for panel in panels or []:
        if not isinstance(panel, dict):
            continue
        out.append(panel)
        out.extend(_collect_panels(panel.get("panels")))
        for row in panel.get("rows") or []:
            if isinstance(row, dict):
                out.extend(_collect_panels(row.get("panels")))
    return out


def _notebook_request(ctx: ToolContext, args: dict[str, Any], method: str,
                      uid: str, body: dict[str, Any] | None) -> Any:
    from ..tools.notebook import _base_path
    path = _base_path(ctx, args)
    if uid:
        path += "/" + _util.path_escape(uid)
    resp = _util.grafana_request(ctx, method, path, json_payload=body, args=args,
                                 what="save chart notebook",
                                 accept_status=(401, 403, 404, 409, 412))
    if resp.status in (401, 403):
        raise _util.ToolError(
            "save-forbidden: The user does not have the permission to save to this "
            "target. The chart is not saved.")
    if resp.status in (409, 412):
        raise _util.ToolError(
            "save-conflict: The notebook changed during the save. The chart is not "
            "saved. Save again.")
    if resp.status == 404:
        raise _util.ToolError(
            "save-not-found: The notebook of the target does not exist. The chart is "
            "not saved.")
    if resp.status not in (200, 201):
        raise _util.ToolError(f"save_chart notebook: unexpected status {resp.status}")
    return _util.json_body(resp)


def _v2_panel(chart: dict[str, Any], panel: dict[str, Any], panel_id: int,
              ds_type: str) -> dict[str, Any]:
    queries = []
    for target in chart.get("queries") or []:
        item = copy.deepcopy(target) if isinstance(target, dict) else {}
        ref_id = str(item.pop("refId", "A"))
        item.pop("datasource", None)
        queries.append({"kind": "PanelQuery", "spec": {
            "refId": ref_id, "hidden": False,
            "query": {"kind": "DataQuery", "group": ds_type, "version": "v0",
                      "datasource": {"name": str(chart.get("datasourceUid") or "")},
                      "spec": item}}})
    return {"kind": "Panel", "spec": {
        "id": panel_id, "title": panel.get("title") or "", "description": "",
        "links": [],
        "data": {"kind": "QueryGroup", "spec": {
            "queries": queries, "transformations": [], "queryOptions": {}}},
        "vizConfig": {"kind": "VizConfig", "group": panel["type"],
                      "version": panel["pluginVersion"],
                      "spec": {"options": panel["options"],
                               "fieldConfig": panel["fieldConfig"]}},
    }}


def _notebook_panel_item(name: str) -> dict[str, Any]:
    return {"kind": "NotebookLayoutItem", "spec": {
        "element": {"kind": "ElementReference", "name": name}, "source": "user"}}


def _save_chart_notebook(args: dict[str, Any], ctx: ToolContext, chart: dict[str, Any],
                         panel: dict[str, Any], dropped: list[str],
                         target: dict[str, Any]) -> dict[str, Any]:
    uid = str(chart.get("datasourceUid") or "")
    if not uid:
        raise _util.ToolError("chart datasourceUid is required for a notebook")
    ds_type = str(_util.datasource(uid, ctx, args).get("type") or "")
    from_ = str(chart.get("from") or "now-1h")
    to = str(chart.get("to") or "now")
    if target["notebookUid"]:
        notebook_uid = str(target["notebookUid"])
        current = _notebook_request(ctx, args, "GET", notebook_uid, None) or {}
        spec = current.get("spec") or {}
        layout = spec.get("layout")
        if not isinstance(layout, dict) or layout.get("kind") != "NotebookLayout":
            raise _util.ToolError(
                f"the notebook {notebook_uid} cannot take the chart: layout is not "
                f"NotebookLayout. The chart is not saved")
        elements = spec.get("elements")
        if not isinstance(elements, dict):
            elements = {}
            spec["elements"] = elements
        panel_id = 1
        for element in elements.values():
            if isinstance(element, dict) and element.get("kind") == "Panel":
                panel_id = max(panel_id, int((element.get("spec") or {}).get("id") or 0) + 1)
        name = f"panel-{panel_id}"
        while name in elements:
            name += "-saved"
        elements[name] = _v2_panel(chart, panel, panel_id, ds_type)
        layout_spec = layout.get("spec")
        if not isinstance(layout_spec, dict):
            layout_spec = {}
            layout["spec"] = layout_spec
        layout_spec["cells"] = list(layout_spec.get("cells") or []) + [_notebook_panel_item(name)]
        _notebook_request(ctx, args, "PUT", notebook_uid, {
            "apiVersion": "dashboard.grafana.app/v2beta1", "kind": "Notebook",
            "metadata": current.get("metadata") or {}, "spec": spec})
        return _util.ok({
            "notebook": {"uid": notebook_uid,
                         "title": str(spec.get("title") or "")},
            "panel": {"id": panel_id, "type": panel["type"]}, "dropped": dropped,
        }, args).to_mcp()
    from ..tools.notebook import _new_spec
    title = str(target["notebookTitle"])
    spec = _new_spec(title, [], [])
    spec["timeSettings"]["from"] = from_
    spec["timeSettings"]["to"] = to
    spec["elements"]["panel-1"] = _v2_panel(chart, panel, 1, ds_type)
    spec["layout"]["spec"]["cells"].append(_notebook_panel_item("panel-1"))
    created = _notebook_request(ctx, args, "POST", "", {
        "apiVersion": "dashboard.grafana.app/v2beta1", "kind": "Notebook",
        "metadata": {"generateName": "notebook-"}, "spec": spec})
    name = str(((created or {}).get("metadata") or {}).get("name") or "")
    if not name:
        raise _util.ToolError("writing the notebook: the answer has no name")
    return _util.ok({
        "notebook": {"uid": name, "title": title},
        "panel": {"id": 1, "type": panel["type"]}, "dropped": dropped,
    }, args).to_mcp()


def save_chart_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``saveChart``: dashboardUid → update, title → создать dashboard."""
    target = _check_target(args)
    chart = args.get("chart")
    if not isinstance(chart, dict):
        raise _util.ToolError("chart is required and must be an object")
    try:
        panel, dropped = core_panel(chart)
    except ChartError as exc:
        raise _util.ToolError(f"{exc}. The chart is not saved") from exc
    _check_version(ctx, args)
    if target["notebookUid"] or target["notebookTitle"]:
        return _save_chart_notebook(args, ctx, chart, panel, dropped, target)
    from_ = str(chart.get("from") or "now-1h")
    to = str(chart.get("to") or "now")
    if target["dashboardUid"]:
        uid = str(target["dashboardUid"])
        resp = _util.grafana_request(
            ctx, "GET", f"/api/dashboards/uid/{_util.path_escape(uid)}",
            args=args, what="fetch dashboard",
            accept_status=(401, 403, 404))
        if resp.status in (401, 403):
            raise _util.ToolError(
                "save-forbidden: The user does not have the permission to save to this "
                "target. The chart is not saved.")
        if resp.status == 404:
            raise _util.ToolError(
                "save-not-found: The dashboard of the target does not exist. The "
                "chart is not saved.")
        payload = _util.json_body(resp) or {}
        dash = payload.get("dashboard") or {}
        if not isinstance(dash, dict):
            raise _util.ToolError("save_chart: dashboard is not a JSON object")
        if dash.get("rows"):
            raise _util.ToolError(
                "save_chart cannot add a panel to a dashboard with the old rows "
                "layout. Open and save the dashboard in Grafana once to upgrade it. "
                "The chart is not saved")
        existing = _collect_panels(dash.get("panels"))
        panel_id = max([int(p.get("id") or 0) for p in existing] + [0]) + 1
        bottom = max([float((p.get("gridPos") or {}).get("y") or 0)
                      + float((p.get("gridPos") or {}).get("h") or 0)
                      for p in existing] + [0.0])
        dash["panels"] = list(existing if not existing else dash.get("panels") or [])
        dash["panels"].append(_saved_panel(chart, panel, panel_id, bottom))
        dash["uid"] = uid
        # version/id из GET: Grafana отклонит запись при изменении dashboard
        # (409/412), поэтому overwrite не ставим.
        body = {"dashboard": dash,
                "folderUid": str((payload.get("meta") or {}).get("folderUid") or ""),
                "message": SAVE_MESSAGE}
        saved = _write_dashboard(ctx, args, body)
        return _util.ok({
            "dashboard": {"uid": saved.get("uid") or uid,
                          "title": str(dash.get("title") or ""),
                          **({"url": saved["url"]} if saved.get("url") else {})},
            "panel": {"id": panel_id, "type": panel["type"]}, "dropped": dropped,
        }, args).to_mcp()
    dashboard = {
        "title": str(target["title"]), "schemaVersion": SCHEMA_VERSION,
        "time": {"from": from_, "to": to},
        "panels": [_saved_panel(chart, panel, 1, 0)],
    }
    saved = _write_dashboard(ctx, args, {
        "dashboard": dashboard, "folderUid": target["folderUid"],
        "message": SAVE_MESSAGE, "overwrite": False})
    uid = saved.get("uid") or dashboard.get("uid") or ""
    return _util.ok({
        "dashboard": {"uid": uid, "title": str(target["title"]),
                      **({"url": saved["url"]} if saved.get("url") else {})},
        "panel": {"id": 1, "type": panel["type"]}, "dropped": dropped,
    }, args).to_mcp()
