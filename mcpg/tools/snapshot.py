"""Домен SDD ``snapshot`` (4 инструмента) — порт Go ``tools/snapshot.go``.

Карта Go-источников (тег ``v2.0.2``): ``tools/snapshot.go`` —
``listSnapshots`` (``GET /api/dashboard/snapshots?query&limit``),
``getSnapshot`` (``GET /api/snapshots/<key>``),
``createSnapshot`` (``POST /api/snapshots``, тело = аргументы целиком),
``deleteSnapshot`` (``DELETE /api/snapshots/<key>``).

Паритет:
    * не-200 → ошибка с текстом Go
      ``<what>: unexpected status <код>: <тело>``;
    * ``create_snapshot``: без ``dashboard`` — ``dashboard is required``;
      ``external=true`` требует ``key`` и ``deleteKey``;
    * ``get``/``delete``: пустой ``key`` → ``snapshot key is required``;
    * ``list_snapshots``: ``query`` обрезается по краям, пустой — не передаётся;
      ``limit`` передаётся только если задан (Grafana по умолчанию 1000).
"""
from __future__ import annotations

from typing import Any, Callable
from urllib.parse import quote

from ..core.context import ToolContext
from . import _util
from ._util import ToolError

MODULE = "snapshot"


def _request(ctx: ToolContext, method: str, path: str, args: dict[str, Any],
             what: str, params: dict[str, Any] | None = None,
             body: Any = None) -> Any:
    """Запрос с текстом ошибки Go: ``<what>: unexpected status <код>: <тело>``."""
    resp = _util.grafana_request(ctx, method, path, params=params, json_payload=body,
                                 args=args, what=what, accept_status=(200,))
    if resp.status != 200:
        raise ToolError(f"{what}: unexpected status {resp.status}: {resp.text()[:1024]}")
    return _util.json_body(resp)


def list_snapshots_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_snapshots``: ``query``/``limit`` как query-параметры."""
    params: dict[str, Any] = {}
    query = str(args.get("query") or "").strip()
    if query:
        params["query"] = query
    if args.get("limit") is not None:
        params["limit"] = int(args["limit"])
    data = _request(ctx, "GET", "/api/dashboard/snapshots", args, "list snapshots",
                    params=params or None)
    if not isinstance(data, list):
        raise ToolError("list snapshots: ожидался JSON-массив")
    return _util.ok(data, args).to_mcp()


def get_snapshot_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``get_snapshot``: ключ обязателен, путь экранируется."""
    key = str(args.get("key") or "").strip()
    if not key:
        raise ToolError("snapshot key is required")
    data = _request(ctx, "GET", f"/api/snapshots/{quote(key, safe='')}", args,
                    "get snapshot")
    if not isinstance(data, dict):
        raise ToolError("get snapshot: ожидался JSON-объект")
    return _util.ok(data, args).to_mcp()


def create_snapshot_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``create_snapshot``: тело — аргументы целиком (как Go: ``args`` в JSON)."""
    dashboard = args.get("dashboard")
    if not isinstance(dashboard, dict) or not dashboard:
        raise ToolError("dashboard is required")
    external = bool(args.get("external"))
    if external and not str(args.get("key") or "").strip():
        raise ToolError("key is required when external is true")
    if external and not str(args.get("deleteKey") or "").strip():
        raise ToolError("deleteKey is required when external is true")

    body: dict[str, Any] = {"dashboard": dashboard}
    for key in ("name", "expires", "external", "key", "deleteKey"):
        if args.get(key) is not None:
            body[key] = args[key]
    data = _request(ctx, "POST", "/api/snapshots", args, "create snapshot", body=body)
    if not isinstance(data, dict):
        raise ToolError("create snapshot: ожидался JSON-объект")
    return _util.ok(data, args).to_mcp()


def delete_snapshot_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``delete_snapshot``: ключ обязателен, путь экранируется."""
    key = str(args.get("key") or "").strip()
    if not key:
        raise ToolError("snapshot key is required")
    data = _request(ctx, "DELETE", f"/api/snapshots/{quote(key, safe='')}", args,
                    "delete snapshot")
    if not isinstance(data, dict):
        raise ToolError("delete snapshot: ожидался JSON-объект")
    return _util.ok(data, args).to_mcp()


#: ключи привязки — имена Go-обработчиков из контрактов SDD
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "listSnapshots": list_snapshots_handler,
    "getSnapshot": get_snapshot_handler,
    "createSnapshot": create_snapshot_handler,
    "deleteSnapshot": delete_snapshot_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
