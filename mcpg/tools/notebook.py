"""Домен notebooks: Grafana app-platform API v2beta1 (issue #11).

Порт Go ``tools/notebooks.go``: list_notebooks, get_notebook_by_uid.
Остальные 5 инструментов группы — заглушки (register_impls).
"""
from __future__ import annotations

import base64
from urllib.parse import quote

from ..core.context import ToolContext
from . import _util
from .navigation import grafana_base_url
from .provisioning import grafana_namespace

DOMAIN_GO = "AddNotebookTools"
MODULE = "notebook"
TOOL_COUNT = 7
GO_LOCATIONS = ()


def _base_path(ctx: ToolContext, args: dict) -> str:
    ns = grafana_namespace(ctx, args)
    return (f"/apis/dashboard.grafana.app/v2beta1/namespaces/"
            f"{quote(ns, safe='')}/notebooks")


def list_notebooks_handler(args: dict, ctx: ToolContext) -> dict:
    """``listNotebooks``: компактные summary, truncated по metadata.continue."""
    limit = int(args.get("limit") or 0)
    resp = _util.grafana_request(ctx, "GET", _base_path(ctx, args),
                                 params={"limit": limit} if limit > 0 else None,
                                 args=args, what="list notebooks")
    body = _util.json_body(resp) or {}
    base = grafana_base_url(ctx)
    summaries = []
    for item in body.get("items") or []:
        meta = item.get("metadata") or {}
        spec = item.get("spec") or {}
        uid = meta.get("name")
        cells = ((spec.get("layout") or {}).get("spec") or {}).get("cells") or []
        summary = {
            "uid": uid,
            "title": spec.get("title"),
            "tags": spec.get("tags") or [],
            "cellCount": len(cells),
            "createdAt": meta.get("creationTimestamp"),
        }
        if base and uid:
            summary["url"] = f"{base}/notebooks/{quote(str(uid), safe='')}"
        summaries.append({k: v for k, v in summary.items() if v not in (None, "", [])})
    truncated = bool((body.get("metadata") or {}).get("continue"))
    return _util.ok({"notebooks": summaries, "truncated": truncated}, args).to_mcp()


def search_notebooks_handler(args: dict, ctx: ToolContext) -> dict:
    """``searchNotebooks``: POST /notebooks/search с SearchQuery."""
    query = str(args.get("query") or "").strip()
    if not query:
        raise _util.ToolError("query is required")
    search_query: dict = {
        "apiVersion": "search.grafana.app/v0alpha1",
        "kind": "SearchQuery",
        "fields": ["title", "tags"],
        "where": {"text": {"value": query}},
    }
    limit = int(args.get("limit") or 0)
    if limit > 0:
        search_query["limit"] = limit
    resp = _util.grafana_request(ctx, "POST", _base_path(ctx, args) + "/search",
                                 json_payload=search_query, args=args,
                                 what="search notebooks")
    body = _util.json_body(resp) or {}
    base = grafana_base_url(ctx)
    summaries = []
    for item in body.get("items") or []:
        resource = item.get("resource") or {}
        fields = item.get("fields") or {}
        uid = resource.get("name")
        summary = {"uid": uid, "title": fields.get("title"),
                   "tags": fields.get("tags") or []}
        if base and uid:
            summary["url"] = f"{base}/notebooks/{quote(str(uid), safe='')}"
        summaries.append({k: v for k, v in summary.items() if v not in (None, "", [])})
    return _util.ok(summaries, args).to_mcp()


def _cell_content(cell: dict) -> dict:
    kind = str(cell.get("kind") or "").lower()
    if kind == "markdown":
        text = str(cell.get("text") or "")
        if not text.strip():
            raise _util.ToolError("markdown cell has no text")
        return {"kind": "Markdown", "spec": {"text": text}}
    if kind == "code":
        code = str(cell.get("code") or "")
        if not code.strip():
            raise _util.ToolError("code cell has no code")
        language = str(cell.get("language") or "") or "promql"
        return {"kind": "Code", "spec": {"language": language, "code": code}}
    raise _util.ToolError(f"unsupported cell kind {kind!r}: use markdown or code")


def _new_spec(title: str, tags: list, cells: list) -> dict:
    spec = {
        "title": title,
        "tags": tags or [],
        "timeSettings": {
            "timezone": "browser", "from": "now-6h", "to": "now",
            "autoRefresh": "",
            "autoRefreshIntervals": ["5s", "10s", "30s", "1m", "5m", "15m",
                                     "30m", "1h", "2h", "1d"],
            "hideTimepicker": False, "fiscalYearStartMonth": 0,
        },
        "elements": {},
        "layout": {"kind": "NotebookLayout", "spec": {"cells": []}},
    }
    seen: dict[str, int] = {}
    for i, cell in enumerate(cells or []):
        try:
            content = _cell_content(cell)
        except _util.ToolError as exc:
            raise _util.ToolError(f"cell {i + 1}: {exc}") from exc
        kind = str(cell.get("kind") or "").lower()
        seen[kind] = seen.get(kind, 0) + 1
        name = f"{kind}-{seen[kind]}"
        spec["elements"][name] = {"kind": "Cell", "spec": {"content": content}}
        spec["layout"]["spec"]["cells"].append({
            "kind": "NotebookLayoutItem",
            "spec": {"element": {"kind": "ElementReference", "name": name},
                     "source": "user"},
        })
    return spec


def create_notebook_handler(args: dict, ctx: ToolContext) -> dict:
    """``createNotebook``: POST ресурса notebook, spec как в UI Grafana."""
    title = str(args.get("title") or "").strip()
    if not title:
        raise _util.ToolError("title is required")
    tags = args.get("tags") or []
    if not isinstance(tags, list):
        raise _util.ToolError("tags must be an array")
    body = {
        "apiVersion": "dashboard.grafana.app/v2beta1",
        "kind": "Notebook",
        "metadata": {"generateName": "notebook-"},
        "spec": _new_spec(title, tags, args.get("cells") or []),
    }
    resp = _util.grafana_request(ctx, "POST", _base_path(ctx, args),
                                 json_payload=body, args=args,
                                 what="create notebook")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def update_notebook_handler(args: dict, ctx: ToolContext) -> dict:
    """``updateNotebook``: GET текущего ресурса → PUT spec с его metadata."""
    uid = str(args.get("uid") or "").strip()
    if not uid:
        raise _util.ToolError("uid is required")
    spec = args.get("spec")
    if not isinstance(spec, dict) or not spec:
        raise _util.ToolError("spec must not be empty")
    layout = spec.get("layout")
    if not isinstance(layout, dict):
        raise _util.ToolError("spec.layout is required and must be an object")
    if layout.get("kind") != "NotebookLayout":
        raise _util.ToolError(
            f'spec.layout.kind must be "NotebookLayout", got {layout.get("kind")!r}')
    path = _base_path(ctx, args) + "/" + quote(uid, safe="")
    current = _util.json_body(_util.grafana_request(
        ctx, "GET", path, args=args, what="read notebook"))
    metadata = (current or {}).get("metadata") or {}
    expected = str(args.get("expectedResourceVersion") or "")
    if expected and expected != metadata.get("resourceVersion"):
        raise _util.ToolError(
            f"notebook {uid} changed since it was read: at resourceVersion "
            f"{metadata.get('resourceVersion')}, expected {expected}")
    resp = _util.grafana_request(ctx, "PUT", path, json_payload={
        "apiVersion": "dashboard.grafana.app/v2beta1",
        "kind": "Notebook",
        "metadata": metadata,
        "spec": spec,
    }, args=args, what="update notebook")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def delete_notebook_handler(args: dict, ctx: ToolContext) -> dict:
    """``deleteNotebook``: DELETE ресурса, текст как в Go."""
    uid = str(args.get("uid") or "").strip()
    if not uid:
        raise _util.ToolError("uid is required")
    _util.grafana_request(ctx, "DELETE",
                          _base_path(ctx, args) + "/" + quote(uid, safe=""),
                          args=args, what="delete notebook")
    return _util.ok({"message": f"Notebook {uid} deleted successfully",
                     "uid": uid}, args).to_mcp()


def render_notebook_pdf_handler(args: dict, ctx: ToolContext) -> dict:
    """``renderNotebookPDF``: PDF через Grafana Image Renderer, embedded resource."""
    from .navigation import to_grafana_time_param

    uid = str(args.get("uid") or "").strip()
    if not uid:
        raise _util.ToolError("uid is required")
    theme = str(args.get("theme") or "")
    if theme and theme not in ("light", "dark"):
        raise _util.ToolError(f"theme must be light or dark, got {theme!r}")
    current = _util.json_body(_util.grafana_request(
        ctx, "GET", _base_path(ctx, args) + "/" + quote(uid, safe=""),
        args=args, what="read notebook"))
    spec = (current or {}).get("spec") or {}
    time_settings = spec.get("timeSettings") or {}
    base = grafana_base_url(ctx)
    params: list[tuple[str, str]] = [("encoding", "pdf")]
    if args.get("from"):
        params.append(("from", to_grafana_time_param(str(args["from"]))))
    if args.get("to"):
        params.append(("to", to_grafana_time_param(str(args["to"]))))
    tz = str(args.get("timeZone") or "")
    if tz:
        params.extend((("timezone", tz), ("tz", tz)))
    if theme:
        params.append(("theme", theme))
    if int(ctx.cfg.org_id or 0) > 0:
        params.append(("targetOrgId", str(int(ctx.cfg.org_id))))
    from urllib.parse import urlencode
    url = (f"{base}/render/notebooks/{quote(uid, safe='')}/render?"
           f"{urlencode(params)}")
    resp = _util.absolute_request(ctx, "GET", url, args=args,
                                  what="render notebook",
                                  extra_headers={"Accept": "application/pdf"},
                                  accept_status=tuple(range(400, 600)))
    if resp.status == 404:
        raise _util.ToolError(
            "image renderer not available: HTTP 404 - ensure the Grafana Image "
            "Renderer service is installed and configured")
    if resp.status != 200:
        detail = resp.body.decode("utf-8", errors="replace")[:1024]
        raise _util.ToolError(
            f"render notebook {uid}: HTTP {resp.status} - {detail}")
    content_type = ""
    for key, value in (resp.headers or {}).items():
        if key.lower() == "content-type":
            content_type = str(value)
    if not content_type.startswith("application/pdf"):
        detail = resp.body.decode("utf-8", errors="replace")[:1024]
        raise _util.ToolError(
            f'render notebook {uid}: expected a PDF, got {content_type!r} - '
            f"{detail} (the caller needs to be able to view the notebook in Grafana)")
    time_range = (f"{args.get('from') or time_settings.get('from') or 'now-6h'} to "
                  f"{args.get('to') or time_settings.get('to') or 'now'}")
    if tz:
        time_range += f" ({tz})"
    summary = (f"Rendered notebook {spec.get('title')!r} ({uid}) as a PDF: "
               f"{len(resp.body)} bytes, time range {time_range}.")
    return {
        "content": [
            {"type": "text", "text": summary},
            {"type": "resource", "resource": {
                "uri": f"grafana://notebooks/{quote(uid, safe='')}.pdf",
                "mimeType": "application/pdf",
                "blob": base64.b64encode(resp.body).decode("ascii"),
            }},
        ],
        "isError": False,
    }


def get_notebook_handler(args: dict, ctx: ToolContext) -> dict:
    """``getNotebookByUID``: полный ресурс notebook (spec как есть)."""
    uid = str(args.get("uid") or "").strip()
    if not uid:
        raise _util.ToolError("uid is required")
    resp = _util.grafana_request(
        ctx, "GET", _base_path(ctx, args) + "/" + quote(uid, safe=""),
        args=args, what="get notebook")
    return _util.ok(_util.json_body(resp), args).to_mcp()


HANDLERS = {
    "listNotebooks": list_notebooks_handler,
    "searchNotebooks": search_notebooks_handler,
    "createNotebook": create_notebook_handler,
    "updateNotebook": update_notebook_handler,
    "deleteNotebook": delete_notebook_handler,
    "renderNotebookPDF": render_notebook_pdf_handler,
    "getNotebookByUID": get_notebook_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
