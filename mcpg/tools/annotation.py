"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена annotation (домен Go AddAnnotationTools, 5 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/annotations.go`` — чтение аннотаций
(``GET /api/annotations``) и справочника тегов (``GET /api/annotations/tags``).
Write-инструменты домена (``create_annotation``, ``update_annotation``,
``delete_annotation``) в профиле ``ro`` не входят в набор и остаются заглушками.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddAnnotationTools'
MODULE = 'annotation'

TOOL_COUNT = 5
GO_LOCATIONS = (
    'tools/annotations.go' + ':' + '133',
    'tools/annotations.go' + ':' + '225',
    'tools/annotations.go' + ':' + '266',
    'tools/annotations.go' + ':' + '56',
    'tools/annotations.go' + ':' + '187',
)


def _int_param(args: dict[str, Any], key: str) -> str | None:
    """Необязательное целое в query: отсутствие ключа не отправляет параметр."""
    value = args.get(key)
    if value is None or value == "":
        return None
    return str(int(value))


def get_annotations_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getAnnotations``: фильтры из аргументов в query-параметры Grafana."""
    params: list[tuple[str, Any]] = []
    for key, param in (("from", "from"), ("to", "to"), ("limit", "limit"),
                       ("panelId", "panelId"), ("userId", "userId")):
        value = _int_param(args, key)
        if value is not None:
            params.append((param, value))
    for key, param in (("alertUid", "alertUid"), ("dashboardUid", "dashboardUid"),
                       ("type", "type")):
        value = args.get(key)
        if value not in (None, ""):
            params.append((param, str(value)))
    for tag in args.get("tags") or []:
        params.append(("tags", str(tag)))
    if args.get("matchAny") is not None:
        params.append(("matchAny", "true" if args["matchAny"] else "false"))
    resp = _util.grafana_request(ctx, "GET", "/api/annotations", params=params or None,
                                 args=args, what="get annotations")
    body = _util.json_body(resp)
    return _util.ok(body, args).to_mcp()


def get_annotation_tags_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getAnnotationTags``: теги аннотаций с фильтром по имени и лимитом."""
    params: list[tuple[str, Any]] = []
    tag = args.get("tag")
    if tag not in (None, ""):
        params.append(("tag", str(tag)))
    limit = _int_param(args, "limit")
    if limit is not None:
        params.append(("limit", limit))
    resp = _util.grafana_request(ctx, "GET", "/api/annotations/tags",
                                 params=params or None, args=args,
                                 what="get annotation tags")
    body = _util.json_body(resp)
    return _util.ok(body, args).to_mcp()


def create_annotation_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``createAnnotation`` — две формы в одном инструменте (SDD annotations §3).

    Graphite-форма при ``format == "graphite"``: обязателен ``what``, а ``when``
    (эпохо-мс) отправляется в секундах. Иначе стандартная форма: обязателен
    ``text``. Времена ``time``/``timeEnd`` тоже эпохо-мс и уходят как есть.
    """
    graphite = str(args.get("format") or "") == "graphite"
    if graphite:
        what = str(args.get("what") or "").strip()
        if not what:
            raise _util.ToolError("'what' is required when format is 'graphite'")
        body: dict[str, Any] = {"what": what}
        when = args.get("when")
        if when not in (None, ""):
            body["when"] = int(when) // 1000
        if args.get("tags") not in (None, []):
            body["tags"] = args["tags"]
        resp = _util.grafana_request(ctx, "POST", "/api/annotations/graphite",
                                     json_payload=body, args=args,
                                     what="create graphite annotation")
    else:
        text = str(args.get("text") or "").strip()
        if not text:
            raise _util.ToolError("'text' is required for standard annotations")
        body = {"text": text}
        for key in ("dashboardUid", "panelId", "time", "timeEnd", "tags", "data"):
            if args.get(key) not in (None, "", []):
                body[key] = args[key]
        resp = _util.grafana_request(ctx, "POST", "/api/annotations",
                                     json_payload=body, args=args,
                                     what="create annotation")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def update_annotation_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``updateAnnotation``: частичное обновление по ``id`` (SDD annotations §4)."""
    ann_id = args.get("id")
    if ann_id in (None, ""):
        raise _util.ToolError("id is required to update an annotation")
    body: dict[str, Any] = {}
    for key in ("text", "tags", "time", "timeEnd", "data"):
        if key in args and args[key] is not None:
            body[key] = args[key]
    if not body:
        raise _util.ToolError("nothing to update: provide text, tags, time, timeEnd or data")
    resp = _util.grafana_request(ctx, "PUT", f"/api/annotations/{int(ann_id)}",
                                 json_payload=body, args=args, what="update annotation")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def delete_annotation_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``deleteAnnotation``: ``id`` должен быть > 0 (SDD annotations §4)."""
    ann_id = int(args.get("id") or 0)
    if ann_id <= 0:
        raise _util.ToolError(
            f"delete annotation: id is required and must be positive, got {ann_id}")
    resp = _util.grafana_request(ctx, "DELETE", f"/api/annotations/{ann_id}",
                                 args=args, what="delete annotation")
    return _util.ok(_util.json_body(resp), args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "createAnnotation": create_annotation_handler,
    "deleteAnnotation": delete_annotation_handler,
    "getAnnotations": get_annotations_handler,
    "getAnnotationTags": get_annotation_tags_handler,
    "updateAnnotation": update_annotation_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику).

    Заглушки недостающих инструментов ставит обёртка ``_util.register_impls``
    (канон ``dmo``/``plain``); в ``ro`` write-инструментов нет вовсе.
    """
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
