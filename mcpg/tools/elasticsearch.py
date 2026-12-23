"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена elasticsearch (домен Go AddElasticsearchTools, 1 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/elasticsearch.go`` + ``es_backend.go`` для datasource
типа ``elasticsearch`` (OpenSearch-бэкенд Go — отдельный тип datasource, в порте
не реализован: тип отклоняется тем же текстом, что у прочих посторонних типов).
Запрос идёт в ``_msearch`` через прокси datasource; NDJSON и разбор ответа —
в ``_elastic.py``.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402
from ._elastic import (  # noqa: E402
    DEFAULT_SEARCH_LIMIT,
    ELASTICSEARCH_DATASOURCE_TYPE,
    MAX_SEARCH_LIMIT,
    OPENSEARCH_DATASOURCE_TYPE,
    execute_msearch,
    time_field_from_datasource,
)

DOMAIN_GO = 'AddElasticsearchTools'
MODULE = 'elasticsearch'

TOOL_COUNT = 1
GO_LOCATIONS = (
    'tools/elasticsearch.go' + ':' + '51',
)


def es_backend_for_datasource(ctx: ToolContext, uid: str,
                              args: dict[str, Any] | None = None) -> tuple[str, str]:
    """Порт ``esBackendForDatasource``: база прокси + поле времени datasource."""
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    ds_type = str(ds.get("type") or "")
    if ds_type not in (ELASTICSEARCH_DATASOURCE_TYPE, OPENSEARCH_DATASOURCE_TYPE):
        raise _util.ToolError(
            f"datasource {uid} is of type {ds_type}, not elasticsearch or opensearch")
    base = f"/api/datasources/proxy/uid/{_util.path_escape(uid)}"
    return base, time_field_from_datasource(ds)


def effective_limit(value: Any) -> int:
    """Ограничение количества документов: ≤0 → 10, >100 → 100 (Go)."""
    limit = int(value or 0)
    if limit <= 0:
        return DEFAULT_SEARCH_LIMIT
    if limit > MAX_SEARCH_LIMIT:
        return MAX_SEARCH_LIMIT
    return limit


def query_elasticsearch_handler(args: dict[str, Any],
                                ctx: ToolContext) -> dict[str, Any]:
    """``queryElasticsearch``: поиск по индексу через ``_msearch``."""
    try:
        base, time_field = es_backend_for_datasource(
            ctx, str(args.get("datasourceUid") or ""), args)
    except _util.ToolError as exc:
        raise _util.ToolError(f"getting backend: {exc}") from exc
    try:
        start_time = _util.parse_time_param(str(args.get("startTime") or ""))
    except _util.TimeParseError as exc:
        raise _util.ToolError(f"parsing start time: {exc}") from exc
    try:
        end_time = _util.parse_time_param(str(args.get("endTime") or ""), is_end=True)
    except _util.TimeParseError as exc:
        raise _util.ToolError(f"parsing end time: {exc}") from exc
    documents = execute_msearch(ctx, f"{base}/_msearch", str(args.get("index") or ""),
                                str(args.get("query") or ""), start_time, end_time,
                                effective_limit(args.get("limit")), time_field, args=args)
    return _util.ok({"documents": documents}, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "queryElasticsearch": query_elasticsearch_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
