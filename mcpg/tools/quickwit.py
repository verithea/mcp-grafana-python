"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена quickwit (домен Go AddQuickwitTools, 1 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/quickwit.go`` — поиск по индексу Quickwit через прокси
datasource (``_elastic/_msearch``). Перед поиском порт читает метаданные индекса
(``indexes?index_id_patterns=``) и требует совместимый timestamp-филд у всех
индексов шаблона; для наносекундного вывода формата — сортировка в
``epoch_nanos_int``. Общие тексты ``_msearch`` — ``_elastic.py``.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import json
from typing import Any, Callable
from urllib.parse import quote

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402
from ._elastic import DEFAULT_SEARCH_LIMIT, MAX_SEARCH_LIMIT, execute_msearch

DOMAIN_GO = 'AddQuickwitTools'
MODULE = 'quickwit'

TOOL_COUNT = 1
GO_LOCATIONS = (
    'tools/quickwit.go' + ':' + '257',
)

#: тип datasource Quickwit (Go ``quickwitDatasourceType``)
QUICKWIT_DATASOURCE_TYPE = "quickwit-quickwit-datasource"


def index_from_datasource(ds: dict[str, Any]) -> str:
    """Порт ``indexFromQuickwitDataSource``: ``jsonData.index``, затем ``database``."""
    json_data = ds.get("jsonData") if isinstance(ds.get("jsonData"), dict) else {}
    index = json_data.get("index")
    if isinstance(index, str) and index:
        return index
    database = ds.get("database")
    return database if isinstance(database, str) and database else ""


def resolve_index(configured: str, index: str) -> str:
    """Порт ``resolveIndex``: явный индекс либо настроенный на datasource."""
    if index:
        return index
    if not configured:
        raise _util.ToolError(
            "no index specified and datasource has no configured index")
    return configured


def matches_pattern(pattern: str, name: str) -> bool:
    """``indexMatchesPattern``: ``*``/``?`` в шаблоне либо точное совпадение."""
    if not pattern:
        return True
    import fnmatch

    return name == pattern or fnmatch.fnmatchcase(name, pattern)


def timestamp_format(field: str, parent: str | None,
                     mappings: list[dict[str, Any]]) -> str:
    """Порт ``findQuickwitTimestampFormat`` (рекурсия по объектам, ``datetime``)."""
    for mapping in mappings or []:
        name = str(mapping.get("name") or "")
        full = f"{parent}.{name}" if parent else name
        if mapping.get("type") == "datetime" and full == field \
                and mapping.get("output_format") is not None:
            return str(mapping.get("output_format"))
        nested = mapping.get("field_mappings")
        if mapping.get("type") == "object" and isinstance(nested, list) and nested:
            found = timestamp_format(field, full, nested)
            if found:
                return found
    return ""


def timestamp_info_from_metadata(metadata: Any) -> tuple[str, str]:
    """Порт ``timestampInfoFromMetadata``: единый timestamp-филд у всех индексов."""
    items = [m for m in (metadata or []) if isinstance(m, dict)]
    if not items:
        raise _util.ToolError("index metadata list is empty")

    def info(item: dict[str, Any]) -> tuple[str, str]:
        cfg = item.get("index_config") if isinstance(item.get("index_config"), dict) else {}
        mapping = cfg.get("doc_mapping") if isinstance(cfg.get("doc_mapping"), dict) else {}
        field = str(mapping.get("timestamp_field") or "")
        fmt = timestamp_format(field, None, mapping.get("field_mappings") or [])
        return field, str(cfg.get("index_id") or ""), fmt

    ref_field, first_id, ref_fmt = info(items[0])
    if not ref_field:
        raise _util.ToolError(
            f'index "{first_id}" has no timestamp field configured')
    for item in items[1:]:
        field, _, fmt = info(item)
        if field != ref_field or fmt != ref_fmt:
            raise _util.ToolError(
                "indexes matching pattern have incompatible timestamp fields, found: "
                f"{ref_field} ({ref_fmt}) and {field} ({fmt})")
    return ref_field, ref_fmt


def timestamp_sort_format(output_format: str) -> str:
    """Порт ``quickwitTimestampSortFormat``: ``nanos`` → ``epoch_nanos_int``."""
    return "epoch_nanos_int" if "nanos" in (output_format or "") else ""


def fetch_metadata(ctx: ToolContext, base: str, index: str,
                   args: dict[str, Any] | None) -> Any:
    """GET метаданных индекса (``indexes?index_id_patterns=``) — тексты Go."""
    params = {"index_id_patterns": index}
    resp = _util.grafana_request(ctx, "GET", f"{base}/indexes", params=params,
                                 args=args, what="fetching index metadata")
    if resp.status != 200:
        body = resp.body.decode("utf-8", errors="replace")[:1024]
        raise _util.ToolError(
            f"fetching index metadata: quickwit metadata API returned status code "
            f"{resp.status}: {body}")
    try:
        return json.loads(resp.body.decode("utf-8") or "null")
    except (UnicodeDecodeError, ValueError) as exc:
        raise _util.ToolError(f"fetching index metadata: unmarshaling index "
                              f"metadata: {exc}") from exc


def query_quickwit_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryQuickwit``: метаданные индекса + ``_msearch`` через прокси."""
    uid = str(args.get("datasourceUid") or "")
    try:
        if not uid:
            raise _util.ToolError("datasourceUid is required")
        ds = _util.datasource(uid, ctx, args)
        ds_type = str(ds.get("type") or "")
        if ds_type != QUICKWIT_DATASOURCE_TYPE:
            raise _util.ToolError(
                f"datasource {uid} is of type {ds_type}, not quickwit")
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

    limit = int(args.get("limit") or 0)
    if limit <= 0:
        limit = DEFAULT_SEARCH_LIMIT
    if limit > MAX_SEARCH_LIMIT:
        limit = MAX_SEARCH_LIMIT

    configured = index_from_datasource(ds)
    resolved = resolve_index(configured, str(args.get("index") or ""))
    if configured and not matches_pattern(configured, resolved):
        raise _util.ToolError(
            f"the requested index {resolved!r} is not compatible with this "
            f"datasource's configured index pattern {configured!r}; use an index that "
            f"matches the pattern or choose a different datasource")

    base = f"/api/datasources/proxy/uid/{_util.path_escape(uid)}"
    time_field, output_format = timestamp_info_from_metadata(
        fetch_metadata(ctx, base, resolved, args))
    documents = execute_msearch(ctx, f"{base}/_elastic/_msearch", resolved,
                                str(args.get("query") or ""), start_time, end_time,
                                limit, time_field,
                                sort_format=timestamp_sort_format(output_format),
                                args=args)
    return _util.ok({"documents": documents}, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "queryQuickwit": query_quickwit_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)


# ссылка на ``quote`` нужна только для совместимости импорта в тестах
_ = quote
