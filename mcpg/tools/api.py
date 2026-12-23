"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена api (домен Go AddAPITools, 1 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/api.go`` в режиме «write-инструменты выключены»
(``AddAPITools``: ``enableWriteTools=false``). Когда к тому же выключены
query-инструменты (``enableQueryTools=false``) Go регистрирует
``APIRequestReadOnlyGetOnly`` — этот вариант и портируется: разрешён **только
GET**, тело и заголовки не отправляются.

Тексты ошибок — дословно Go (``doAPIRequest``, ``apiRequestReadOnlyGetOnly``):
``grafana URL is not configured``, ``unsupported HTTP method: %s``,
``method %s is not allowed in read-only mode; only GET requests are permitted``,
``endpoint must be a relative path starting with '/' (got %q)``,
``invalid jq expression: %w``, ``apply jq expression: %w``.
Не-2xx ответ **не** является ошибкой: инструмент отдаёт ``{status, headers, data}``,
а не-JSON тело уходит строкой (``result.Data = string(respBody)``).

jq: зависимость Go (``gojq``) в порт не переносится (stdlib-only). Подмножество
поддерживает то, что реально нужно агенту — обход полей и индексов
(``.a.b[0].c``, ``.a[] | .b``); нераспознанная форма даёт ту же ошибку
``invalid jq expression``, что и Go, а не тихо возвращает нефильтрованные данные.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import json
import re
from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddAPITools'
MODULE = 'api'

TOOL_COUNT = 1
GO_LOCATIONS = (
    'tools/api.go' + ':' + '208',
)

#: методы, которые Go пропускает в ``doAPIRequest`` (карта ``allowedMethods``)
ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})
#: методы, разрешённые режимом read-only (Go: GET и POST к query-эндпоинтам)
READ_ONLY_METHODS = frozenset({"GET"})

#: поле тела, которое Go добавляет в результат при ошибке ``json.Unmarshal``
_CONTENT_TYPE_HEADER = "Content-Type"


def _go_quote(text: str) -> str:
    """``%q`` Go для строки: кавычки и экранирование как у ``strconv.Quote``."""
    out = ['"']
    for ch in text:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


# --- jq (подмножество, stdlib-only) ------------------------------------------

_INDEX = re.compile(r"\[(\d*)\]")
_FIELD = re.compile(r"\.([A-Za-z_][A-Za-z0-9_]*)")


class _JQSyntaxError(Exception):
    """Синтаксическая ошибка jq-выражения (→ ``invalid jq expression``)."""


def _parse_jq(expr: str) -> list[list[tuple[str, Any]]]:
    """Разобрать jq в список этапов: этап = шаги над списком значений.

    Поддержано: ``.a.b``, ``.a[0]`, ``.a[]`, ``.a[] | .b`, ведущая ``.``,
    несколько этапов через ``|``. Пустое выражение и ``.`` — тождество.
    """
    text = expr.strip()
    if text in ("", "."):
        return []
    stages: list[list[tuple[str, Any]]] = []
    for chunk in text.split("|"):
        chunk = chunk.strip()
        if not chunk:
            raise _JQSyntaxError("pipe with empty stage")
        if not chunk.startswith("."):
            raise _JQSyntaxError(f"unsupported expression {chunk!r}")
        steps: list[tuple[str, Any]] = []
        pos = 1
        while pos < len(chunk):
            rest = chunk[pos:]
            match_field = _FIELD.match(rest)
            match_index = _INDEX.match(rest)
            if match_field:
                steps.append(("field", match_field.group(1)))
                pos += match_field.end()
            elif match_index:
                raw = match_index.group(1)
                steps.append(("index", int(raw)) if raw else ("iter", None))
                pos += match_index.end()
            else:
                raise _JQSyntaxError(f"unsupported step {rest!r}")
        stages.append(steps)
    return stages


def apply_jq(expr: str, parsed: Any) -> Any:
    """Порт ``applyJQ``: поток результатов, один — как есть, несколько — списком."""
    try:
        stages = _parse_jq(expr)
    except _JQSyntaxError as exc:
        raise _util.ToolError(f"invalid jq expression: {exc}") from exc
    current: list[Any] = [parsed]
    for steps in stages:
        results: list[Any] = []
        for value in current:
            values = [value]
            for kind, arg in steps:
                nxt: list[Any] = []
                for item in values:
                    if kind == "field":
                        if isinstance(item, dict) and arg in item:
                            nxt.append(item[arg])
                    elif kind == "index":
                        if isinstance(item, list) and -len(item) <= arg < len(item):
                            nxt.append(item[arg])
                    else:  # iter
                        if isinstance(item, list):
                            nxt.extend(item)
                        elif isinstance(item, dict):
                            nxt.extend(item.values())
                values = nxt
            results.extend(values)
        current = results
    if len(current) == 1:
        return current[0]
    return current


# --- запрос ------------------------------------------------------------------


def _result_headers(resp: Any) -> dict[str, str]:
    """Go отдаёт ``map[string]string{"Content-Type": …}`` — поле всегда есть."""
    content_type = ""
    for key, value in (resp.headers or {}).items():
        if str(key).lower() == _CONTENT_TYPE_HEADER.lower():
            content_type = str(value)
    return {_CONTENT_TYPE_HEADER: content_type}


def do_api_request(ctx: ToolContext, endpoint: str, method: str, body: str,
                   headers: dict[str, str], jq_expr: str) -> dict[str, Any]:
    """Порт ``doAPIRequest`` для read-only: проверки до сети, тело JSON строкой."""
    cfg = ctx.cfg
    if not (cfg.url or ""):
        raise _util.ToolError("grafana URL is not configured")
    method_upper = (method or "").upper() or "GET"
    if method_upper not in ALLOWED_METHODS:
        raise _util.ToolError(f"unsupported HTTP method: {method_upper}")
    if not endpoint.startswith("/"):
        raise _util.ToolError(
            "endpoint must be a relative path starting with '/' "
            f"(got {_go_quote(endpoint)})")
    # jq разбирается ДО запроса (как в Go): ошибка выражения не ходит в сеть
    if jq_expr:
        try:
            _parse_jq(jq_expr)
        except _JQSyntaxError as exc:
            raise _util.ToolError(f"invalid jq expression: {exc}") from exc

    payload: Any = None
    extra_headers: dict[str, str] = dict(headers or {})
    if body:
        extra_headers.setdefault(_CONTENT_TYPE_HEADER, "application/json")
        try:
            payload = json.loads(body)
        except ValueError:
            # Go передаёт тело как есть строкой; транспорт ядра принимает строку
            payload = body

    resp = _util.grafana_request(ctx, method_upper, endpoint, json_payload=payload,
                                 args=None, what="do request",
                                 extra_headers=extra_headers or None,
                                 accept_status=tuple(range(200, 600)))
    result: dict[str, Any] = {"status": resp.status, "headers": _result_headers(resp)}

    raw = resp.body.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(raw) if raw.strip() else None
    except ValueError:
        result["data"] = raw
        return result
    if jq_expr:
        try:
            result["data"] = apply_jq(jq_expr, parsed)
        except _util.ToolError as exc:
            raise _util.ToolError(f"apply jq expression: {exc}") from exc
    else:
        result["data"] = parsed
    return result


def grafana_api_request_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``grafana_api_request`` в режиме read-only (``APIRequestReadOnlyGetOnly``)."""
    method = (args.get("method") or "GET")
    method_upper = str(method).upper() or "GET"
    endpoint = str(args.get("endpoint") or "")
    if method_upper not in READ_ONLY_METHODS:
        raise _util.ToolError(
            f"method {method_upper} is not allowed in read-only mode; "
            "only GET requests are permitted")
    result = do_api_request(ctx, endpoint, method_upper, "",
                            args.get("headers") or {}, str(args.get("jq") or ""))
    return _util.ok(result, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "apiRequest": grafana_api_request_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
