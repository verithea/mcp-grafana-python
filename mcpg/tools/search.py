"""Домен SDD ``search`` (2 инструмента) — порт Go ``tools/search.go``.

Карта Go-источников (тег ``v2.0.2``): ``tools/search.go`` — ``searchDashboards``
и ``searchFolders`` через общий ``GET /api/search`` (``type=dash-db`` /
``type=dash-folder``), ответ — ``HitList`` → slim-хиты.

Правила паритета:
    * ``search_dashboards``: ``query``/``folderUid``/``tag``/``starred``,
      ``limit`` по умолчанию 50, потолок 100, ``page`` (1-indexed);
      ``hasMore = len(результата) == limit`` (Grafana не отдаёт общий счётчик);
    * ``search_folders``: только ``query`` + ``type=dash-folder``; ``hasMore``
      не отдаётся (Go его не заполняет — поле опускается, а не ставится false);
    * хиты: ``uid/title/url``, ``type``/``folderUid``/``folderTitle``/
      ``description`` — только непустые, ``tags`` — только если есть.
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.context import ToolContext
from . import _util
from ._util import ToolError

MODULE = "search"

DASHBOARD_TYPE = "dash-db"
FOLDER_TYPE = "dash-folder"
DEFAULT_LIMIT = 50
MAX_LIMIT = 100


def _summarize_hits(hits: Any) -> list[dict[str, Any]]:
    """Порт ``summarizeHitList``: slim-хит, пустые поля опускаются."""
    if not isinstance(hits, list):
        raise ToolError("search: ожидался JSON-массив хитов")
    out: list[dict[str, Any]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        row: dict[str, Any] = {
            "uid": hit.get("uid", ""),
            "title": hit.get("title", ""),
            "url": hit.get("url", ""),
        }
        for key in ("type", "folderUid", "folderTitle", "description"):
            if hit.get(key):
                row[key] = hit[key]
        if hit.get("tags"):
            row["tags"] = list(hit["tags"])
        out.append(row)
    return out


def _search(ctx: ToolContext, params: dict[str, Any], args: dict[str, Any],
            what: str) -> list[dict[str, Any]]:
    resp = _util.grafana_request(ctx, "GET", "/api/search", params=params, args=args,
                                 what=what)
    return _summarize_hits(_util.json_body(resp))


def search_dashboards_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``search_dashboards``: фильтры + пагинация (``type=dash-db``)."""
    params: dict[str, Any] = {"type": DASHBOARD_TYPE}
    if args.get("query"):
        params["query"] = args["query"]
    if args.get("folderUid"):
        # Go: SetFolderUIDs([]string{uid}) → query-параметр folderUIDs
        params["folderUIDs"] = args["folderUid"]
    if args.get("tag"):
        params["tag"] = args["tag"]
    if args.get("starred"):
        params["starred"] = "true"
    try:
        limit = int(args.get("limit") or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"limit должен быть целым: {args.get('limit')!r}") from exc
    if limit <= 0:
        limit = DEFAULT_LIMIT
    if limit > MAX_LIMIT:
        limit = MAX_LIMIT
    try:
        page = int(args.get("page") or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"page должен быть целым: {args.get('page')!r}") from exc
    if page <= 0:
        page = 1
    params["limit"] = limit
    params["page"] = page

    hits = _search(ctx, params, args, "search dashboards")
    payload = {
        "dashboards": hits,
        "total": len(hits),
        "hasMore": len(hits) == limit,
    }
    return _util.ok(payload, args).to_mcp()


def search_folders_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``search_folders``: ``type=dash-folder``; ``hasMore`` не отдаётся (как Go)."""
    params: dict[str, Any] = {"type": FOLDER_TYPE}
    if args.get("query"):
        params["query"] = args["query"]
    hits = _search(ctx, params, args, "search folders")
    payload = {"dashboards": hits, "total": len(hits)}
    return _util.ok(payload, args).to_mcp()


#: ключи привязки — имена Go-обработчиков из контрактов SDD
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "searchDashboards": search_dashboards_handler,
    "searchFolders": search_folders_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
