"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена asserts (домен Go AddAssertsTools, 1 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/asserts.go`` — сводка ассертов приложения Grafana
Asserts. Запрос идёт в ресурс плагина
``/api/plugins/grafana-asserts-app/resources/asserts/api-server/v1/assertions/llm-summary``
и возвращает **текст ответа** (не JSON-объект): так устроен Go-обработчик.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddAssertsTools'
MODULE = 'asserts'

TOOL_COUNT = 1
GO_LOCATIONS = (
    'tools/asserts.go' + ':' + '141',
)

#: база API приложения Asserts (Go ``newAssertsClient``)
ASSERTS_API_PATH = "/api/plugins/grafana-asserts-app/resources/asserts/api-server"
#: путь сводки (Go ``"/v1/assertions/llm-summary"``)
ASSERTS_SUMMARY_PATH = "/v1/assertions/llm-summary"
#: категории алертов в теле запроса — дословно Go
ALERT_CATEGORIES = ("saturation", "amend", "anomaly", "failure", "error")


def build_request_body(args: dict[str, Any], start_ms: int, end_ms: int) -> dict[str, Any]:
    """Порт ``requestBody``: ключи сущностей, пустой список источников подсказок."""
    scope: dict[str, Any] = {}
    for key, name in (("env", "env"), ("site", "site"), ("namespace", "namespace")):
        value = str(args.get(key) or "")
        if value:
            scope[name] = value
    return {
        "startTime": start_ms,
        "endTime": end_ms,
        "entityKeys": [{"name": str(args.get("entityName") or ""),
                        "type": str(args.get("entityType") or ""),
                        "scope": scope}],
        "suggestionSrcEntities": [],
        "alertCategories": list(ALERT_CATEGORIES),
    }


def get_assertions_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``getAssertions``: POST сводки и выдача текста ответа как есть."""
    from datetime import timezone

    try:
        start = _util.parse_time_param(str(args.get("startTime") or ""))
    except _util.TimeParseError as exc:
        raise _util.ToolError(f"parsing start time: {exc}") from exc
    try:
        end = _util.parse_time_param(str(args.get("endTime") or ""), is_end=True)
    except _util.TimeParseError as exc:
        raise _util.ToolError(f"parsing end time: {exc}") from exc
    start_ms = int(round(start.astimezone(timezone.utc).timestamp() * 1000)) if start else 0
    end_ms = int(round(end.astimezone(timezone.utc).timestamp() * 1000)) if end else 0

    body = build_request_body(args, start_ms, end_ms)
    resp = _util.grafana_request(ctx, "POST", ASSERTS_API_PATH + ASSERTS_SUMMARY_PATH,
                                 json_payload=body, args=args,
                                 what="request failed", accept_status=tuple(range(400, 600)))
    text = resp.body.decode("utf-8", errors="replace")
    if resp.status != 200:
        raise _util.ToolError(f"failed to fetch data: request failed with status "
                              f"{resp.status}: {text}")
    return text


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "getAssertions": get_assertions_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
