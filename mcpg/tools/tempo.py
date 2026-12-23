"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена tempo (домен Go AddTempoTools, 7 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

from typing import Any

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402  (после guard импорта)
from ..core.errors import BackendError  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddTempoTools'
MODULE = 'tempo'

TOOL_COUNT = 8
GO_LOCATIONS = (
    'tools/tempo.go' + ':' + '736',
    'tools/tempo.go' + ':' + '723',
    'tools/tempo.go' + ':' + '772',
    'tools/tempo.go' + ':' + '748',
    'tools/tempo.go' + ':' + '760',
    'tools/tempo.go' + ':' + '711',
    'tools/tempo.go' + ':' + '699',
)


# --- реализация домена -------------------------------------------------------

#: лимит тела ответа Go (``readResponseBody``/``defaultResponseLimitBytes``)
MAX_BODY_BYTES = 10 * 1024 * 1024
#: порог сводки имён атрибутов (Go ``tempoAttributeNamesSummaryThreshold``)
ATTR_NAMES_SUMMARY_THRESHOLD = 32_000
#: заголовок LLM-формата Tempo (Go ``tempoAcceptLLM``)
ACCEPT_LLM = "application/vnd.grafana.llm"
#: форма запроса метрик TraceQL (Go ``annotateTraceQLParseError``)
METRICS_QUERY_HINT = (
    "TraceQL metrics queries take the form '{ <spanset filter> } | <aggregation> "
    "[by (<attribute>)]'."
    "\nWorking example: {resource.service.name=\"checkout\"} | "
    "quantile_over_time(span:duration, .99) by (span.name)"
    "\nCommon mistakes: a PromQL range selector such as [5m]; a 'where' clause; "
    "'by (...)' placed before the aggregation instead of after;"
    " a bare 'duration' instead of the 'span:duration' intrinsic; an aggregation "
    "name missing its '_over_time' suffix (count_over_time, not count)."
    "\nCall get_tempo_traceql_docs with topic 'metrics' for the full reference."
)


class TempoBackend:
    """Прокси datasource Tempo (Go ``tempoBackend``): ``/api/datasources/proxy/uid/<uid>``.

    ``doGet``/``doPost`` возвращают **сырое тело** (строка), потому что Tempo
    отдаёт ``application/vnd.grafana.llm`` — формат, который домен не разбирает,
    а передаёт как есть с метками ``type``/``encoding`` (Go ``tempoToolResult``).
    """

    def __init__(self, ctx: ToolContext, uid: str, args: dict[str, Any]):
        self.ctx = ctx
        self.uid = uid
        self.args = args

    def _call(self, method: str, path: str, params: dict[str, Any] | None) -> str:
        resp = _util.grafana_request(
            self.ctx, method,
            f"/api/datasources/proxy/uid/{self.uid}{path}",
            params=params or None, args=self.args, what=path,
            extra_headers={"Accept": ACCEPT_LLM},
        )
        body = resp.text()
        if len(body.encode("utf-8")) > MAX_BODY_BYTES:
            raise _util.ToolError(
                f"tempo: ответ превышает лимит {MAX_BODY_BYTES} Б")
        return body

    def get(self, path: str, params: dict[str, Any] | None = None) -> str:
        return self._call("GET", path, params)

    def post(self, path: str, payload: Any) -> str:
        resp = _util.grafana_request(
            self.ctx, "POST",
            f"/api/datasources/proxy/uid/{self.uid}{path}",
            json_payload=payload, args=self.args, what=path,
            extra_headers={"Accept": ACCEPT_LLM},
        )
        body = resp.text()
        if len(body.encode("utf-8")) > MAX_BODY_BYTES:
            raise _util.ToolError(
                f"tempo: ответ превышает лимит {MAX_BODY_BYTES} Б")
        return body


def _backend(args: dict[str, Any], ctx: ToolContext) -> TempoBackend:
    """Разрешить datasource и проверить тип (Go ``tempoBackendForDatasource``)."""
    uid = str(args.get("datasourceUid") or "")
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype != "tempo":
        raise _util.ToolError(
            f"datasource {uid} is of type {dtype}, not tempo")
    return TempoBackend(ctx, uid, args)


def _result(body: str, content_type: str, encoding: str,
            args: dict[str, Any]) -> dict[str, Any]:
    """MCP-конверт Tempo: тело как есть + ``_meta.type``/``_meta.encoding``."""
    return _util.ok(body, args).to_mcp(
        meta={"type": content_type, "encoding": encoding})


# --- TraceQL-константы (порт ``tempoFilterHasOR``) ----------------------------


def filter_has_or(query: str) -> bool:
    """``||`` вне кавычек (Tempo 2.10 молча сводит OR-фильтр к пустому)."""
    in_quote = False
    i = 0
    while i < len(query):
        ch = query[i]
        if ch == "\\" and in_quote:
            i += 2
            continue
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote and ch == "|" and i + 1 < len(query) and query[i + 1] == "|":
            return True
        i += 1
    return False


def annotate_parse_error(message: str) -> str:
    """Дописать пример к ошибке разбора TraceQL (Go ``annotateTraceQLParseError``)."""
    if "parse error" not in message:
        return message
    return message + "\n\n" + METRICS_QUERY_HINT


def _hex_id(value: str, size: int) -> bool:
    """Строка ровно ``size`` hex-символов."""
    return len(value) == size and all(c in "0123456789abcdefABCDEF" for c in value)


def _optional_range(start: str, end: str, start_name: str, end_name: str
                    ) -> tuple[int | None, int | None]:
    """Пара границ (эпоха в нано) или ``(None, None)`` (Go ``parseOptionalTimeRange``)."""
    if (start == "") != (end == ""):
        raise _util.ToolError(
            f'arguments "{start_name}" and "{end_name}" must be provided together')
    if start == "":
        return None, None
    left = _util.parse_time_param(start, is_end=False)
    right = _util.parse_time_param(end, is_end=True)
    return _util.unix_nanos(left), _util.unix_nanos(right)


# --- обработчики (ключ — Go-обработчик) --------------------------------------


TEMPO_EXCEPTIONS_LIMIT = 300
TEMPO_EXCEPTIONS_SPSS = 10
TEMPO_EXCEPTIONS_PROJECTION = (
    "select(resource.service.name, event.exception.message, event.exception.type) "
    "with(most_recent=true)")


def _collapse_space(text: str) -> str:
    return " ".join(str(text).split())


def _normalize_exception_message(message: str) -> str:
    import re as _re

    text = _collapse_space(message)
    for pattern, repl in (
        (r"(?i)\bhttps?://\S+", "<url>"),
        (r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b", "<uuid>"),
        (r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "<ip>"),
        (r"(?i)\b0x[0-9a-f]+\b", "<hex>"),
        (r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\b", "<timestamp>"),
        (r"(?i)\b([a-z][a-z0-9._-]*id)=([a-z0-9_-]+)\b", r"\1=<id>"),
        (r"\b\d+\b", "<num>"),
    ):
        text = _re.sub(pattern, repl, text)
    return text


def _grouping_key(normalized: str, typ: str, service: str) -> str:
    return "|".join((service, typ, normalized[:20], normalized[-20:], str(len(normalized))))


def _span_attrs(attrs: list[dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for attr in attrs or []:
        value = (attr or {}).get("value") or {}
        if isinstance(value, dict) and value.get("stringValue"):
            out[str(attr.get("key") or "")] = str(value["stringValue"])
    return out


def _tempo_exceptions_query(filter_text: str) -> str:
    text = filter_text.strip()
    if not text or text in ("{}", "{ }"):
        return "{ status = error } | " + TEMPO_EXCEPTIONS_PROJECTION
    if "|" in text:
        raise _util.ToolError(
            f"query must be one TraceQL spanset such as '{{ resource.service.name = \"checkout\" }}'; got {text!r}")
    inner = text[1:-1] if text.startswith("{") and text.endswith("}") else None
    if inner is None or inner.count("(") != inner.count(")"):
        raise _util.ToolError(
            f"query must be one TraceQL spanset such as '{{ resource.service.name = \"checkout\" }}'; got {text!r}")
    return "{ (" + inner.strip() + ") && status = error } | " + TEMPO_EXCEPTIONS_PROJECTION


def _aggregate_exceptions(body: dict[str, Any]) -> dict[str, Any]:
    groups: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    omitted = 0
    traces = body.get("traces") or []
    for trace in traces:
        sets = trace.get("spanSets")
        if not sets and trace.get("spanSet"):
            sets = [trace["spanSet"]]
        for span_set in sets or []:
            omitted += max(0, int(span_set.get("matched") or 0)
                           - len(span_set.get("spans") or []))
            for span in span_set.get("spans") or []:
                attrs: dict[str, str] = {}
                attrs.update(_span_attrs(span_set.get("attributes")))
                attrs.update(_span_attrs(span.get("attributes")))
                message = _normalize_exception_message(
                    attrs.get("event.exception.message") or attrs.get("exception.message") or "")
                if not message:
                    continue
                typ = attrs.get("event.exception.type") or attrs.get("exception.type") or "Unknown"
                service = attrs.get("resource.service.name") or attrs.get("service.name") or ""
                key = _grouping_key(message, typ, service)
                group = groups.get(key)
                if group is None:
                    group = {"service": service, "type": typ, "message": message,
                             "occurrences": 0, "lastSeen": ""}
                    groups[key] = group
                    order.append(key)
                group["occurrences"] += 1
                start = str(span.get("startTimeUnixNano") or "")
                if start.isdigit():
                    from datetime import datetime, timezone
                    seconds = int(start) / 1e9
                    when = datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%m-%d %H:%M:%S")
                    if when > group["lastSeen"]:
                        group["lastSeen"] = when
    order.sort(key=lambda k: -groups[k]["occurrences"])
    return {"tracesSampled": len(traces), "spansOmitted": omitted,
            "exceptions": [groups[k] for k in order]}


def _exceptions_markdown(result: dict[str, Any], limit: int) -> str:
    rows = result["exceptions"]
    if not rows:
        return "no exceptions found\n"
    lines = ["| SERVICE | TYPE | OCCURRENCES | LAST_SEEN | MESSAGE |",
             "| --- | --- | --- | --- | --- |"]
    for row in rows:
        cells = [str(row["service"]), str(row["type"]), str(row["occurrences"]),
                 str(row["lastSeen"]), str(row["message"]).replace("|", "\\|")]
        lines.append("| " + " | ".join(cells) + " |")
    notes = []
    if result["spansOmitted"]:
        notes.append(f"Tempo omitted {result['spansOmitted']} matching spans, so counts "
                     f"are lower bounds. Narrow the query.")
    if result["tracesSampled"] >= limit:
        advice = ("Narrow the query or time range." if limit < TEMPO_EXCEPTIONS_LIMIT
                  else f"Raise limit (max {TEMPO_EXCEPTIONS_LIMIT}) or narrow the query.")
        notes.append(f"Counts use the first {result['tracesSampled']} traces "
                     f"({TEMPO_EXCEPTIONS_SPSS} spans each). {advice}")
    if notes:
        lines.extend([""] + [f"- {n}" for n in notes])
    return "\n".join(lines) + "\n"


def query_tempo_exceptions_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryTempoExceptions``: span search + агрегация как Exceptions tab."""
    limit = int(args.get("limit") or 0) or TEMPO_EXCEPTIONS_LIMIT
    if limit < 1 or limit > TEMPO_EXCEPTIONS_LIMIT:
        raise _util.ToolError(
            f"limit must be from 1 to {TEMPO_EXCEPTIONS_LIMIT}; got {args.get('limit')}")
    query = _tempo_exceptions_query(str(args.get("query") or ""))
    bounds = _util.tempo_time_bounds(str(args.get("start") or ""),
                                     str(args.get("end") or ""), unit="s")
    params = {"q": query, "limit": str(limit), "spss": str(TEMPO_EXCEPTIONS_SPSS),
              **bounds}
    body = _backend(args, ctx).get("/api/search", params)
    try:
        parsed = __import__("json").loads(body)
    except ValueError as exc:
        raise _util.ToolError(f"failed to parse span search response: {exc}") from exc
    result = _aggregate_exceptions(parsed if isinstance(parsed, dict) else {})
    return _result(_exceptions_markdown(result, limit), "exceptions", "markdown", args)


def search_tempo_traces_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``searchTempoTraces``: ``GET /api/search`` с TraceQL-запросом (эпоха в с)."""
    backend = _backend(args, ctx)
    bounds = _util.tempo_time_bounds(
        str(args.get("start") or ""), str(args.get("end") or ""), unit="s")
    params: dict[str, Any] = {"q": str(args.get("query") or ""), **bounds}
    body = backend.get("/api/search", params)
    return _result(body, "search-results", "json", args)


def query_tempo_metrics_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryTempoMetrics``: ``/api/metrics/query`` (instant) или ``_range`` (range).

    Время — в **наносекундах** (как требует metrics-API Tempo); форма ответа
    ``metrics``, а не ``trace`` — отсюда отдельный ``type``.
    """
    backend = _backend(args, ctx)
    bounds = _util.tempo_time_bounds(
        str(args.get("start") or ""), str(args.get("end") or ""), unit="n")
    params: dict[str, Any] = {"q": str(args.get("query") or ""), **bounds}
    query_type = str(args.get("type") or "") or "range"
    if query_type == "instant":
        endpoint, result_type = "/api/metrics/query", "metrics-instant"
    elif query_type == "range":
        endpoint, result_type = "/api/metrics/query_range", "metrics-range"
    else:
        raise _util.ToolError(
            f'invalid type "{query_type}": must be "instant" or "range"')
    try:
        body = backend.get(endpoint, params)
    except (BackendError, _util.ToolError) as exc:
        # BackendError (HTTP ≥ 400 с телом Tempo) — не ToolError: ловим оба
        raise _util.ToolError(annotate_parse_error(str(exc))) from exc
    return _result(body, result_type, "json", args)


def get_tempo_trace_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getTempoTrace``: ``GET /api/v2/traces/<id>``; пустой трейс = «not found»."""
    focus = args.get("focus_span_id")
    if focus is not None:
        focus = str(focus)
        if not _hex_id(focus, 16):
            raise _util.ToolError(
                "focus_span_id must be 16 hexadecimal characters")
    backend = _backend(args, ctx)
    trace_id = str(args.get("trace_id") or "")
    body = backend.get("/api/v2/traces/" + _path_escape(trace_id))
    if _trace_is_empty(body):
        raise _util.ToolError("tempo API returned 404: trace not found")
    return _result(body, "trace", "json", args)


def _path_escape(value: str) -> str:
    """``url.PathEscape`` (кроме ``/`` Go экранирует и остальное — минимум)."""
    from urllib.parse import quote

    return quote(value, safe="")


def _trace_is_empty(body: str) -> bool:
    """v2-эндпоинт на неизвестный ID отвечает 200 и пустым трейсом (Go-комментарий)."""
    import json as _json

    try:
        payload = _json.loads(body or "null")
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    if not payload:
        return True
    if "trace" not in payload:
        return False
    return "".join(str(payload["trace"]).split()) == "{}"


def diff_tempo_traces_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``diffTempoTraces``: ``POST /api/v2/traces/diff`` (границы — нано или опущены)."""
    backend = _backend(args, ctx)
    fmt = str(args.get("format") or "") or "trace-summary-v0-composed"
    base_start, base_end = _optional_range(
        str(args.get("base_start") or ""), str(args.get("base_end") or ""),
        "base_start", "base_end")
    cmp_start, cmp_end = _optional_range(
        str(args.get("compare_start") or ""), str(args.get("compare_end") or ""),
        "compare_start", "compare_end")

    def part(trace_id: Any, start: int | None, end: int | None) -> dict[str, Any]:
        item: dict[str, Any] = {"traceID": str(trace_id or "")}
        if start is not None:
            item["start"] = start
        if end is not None:
            item["end"] = end
        return item

    payload = {
        "base": part(args.get("base_trace_id"), base_start, base_end),
        "compare": part(args.get("compare_trace_id"), cmp_start, cmp_end),
        "format": fmt,
    }
    body = backend.post("/api/v2/traces/diff", payload)
    return _result(body, "trace-diff", "json", args)


def summarize_attribute_names(body: str) -> str | None:
    """Сводка ``{scopes: [{name, tags}]}`` → текст (Go ``summarizeTempoAttributeNames``)."""
    import json as _json

    try:
        payload = _json.loads(body)
    except ValueError:
        return None
    scopes = payload.get("scopes") if isinstance(payload, dict) else None
    if not isinstance(scopes, list):
        return None
    lines = ["Response too large to return in full. Attribute counts per scope:", ""]
    total = 0
    for scope in scopes:
        tags = scope.get("tags") or []
        total += len(tags)
        lines.append(f"  {scope.get('name')}: {len(tags)} attributes")
    lines.append("")
    lines.append(f"Total: {total} attributes across {len(scopes)} scopes.")
    lines.append("Call again with the scope parameter (e.g. scope=resource or "
                 "scope=span) to see the attribute names for a specific scope.")
    return "\n".join(lines)


def list_tempo_attribute_names_handler(args: dict[str, Any],
                                       ctx: ToolContext) -> dict[str, Any]:
    """``listTempoAttributeNames``: ``/api/v2/search/tags``; большой ответ — сводкой."""
    backend = _backend(args, ctx)
    scope = str(args.get("scope") or "")
    params: dict[str, Any] = {}
    if scope:
        params["scope"] = scope
    body = backend.get("/api/v2/search/tags", params)
    if not scope and len(body) > ATTR_NAMES_SUMMARY_THRESHOLD:
        summary = summarize_attribute_names(body)
        if summary is not None:
            return _result(summary, "attribute-names-summary", "text", args)
    return _result(body, "attribute-names", "json", args)


def list_tempo_attribute_values_handler(args: dict[str, Any],
                                        ctx: ToolContext) -> dict[str, Any]:
    """``listTempoAttributeValues``: OR-фильтр отклоняется явно (Tempo его съедает)."""
    backend = _backend(args, ctx)
    filter_query = str(args.get("filter-query") or "")
    params: dict[str, Any] = {}
    if filter_query:
        if filter_has_or(filter_query):
            raise _util.ToolError(
                "OR conditions (||) are not supported in filter queries — Tempo "
                "silently reduces them to an empty filter, returning unfiltered "
                "values. Use separate calls for each alternative instead.")
        params["q"] = filter_query
    name = str(args.get("name") or "")
    body = backend.get("/api/v2/search/tag/" + _path_escape(name) + "/values", params)
    return _result(body, "attribute-values", "json", args)


def get_tempo_traceql_docs_handler(args: dict[str, Any],
                                   ctx: ToolContext) -> dict[str, Any]:
    """``getTempoTraceQLDocs``: статическая справка TraceQL (без сети)."""
    topic = str(args.get("topic") or "")
    if topic not in TRACEQL_DOCS:
        raise _util.ToolError(
            f'invalid topic "{topic}": must be "basic", "aggregates", "structural", or "metrics"')
    return _result(TRACEQL_DOCS[topic], "traceql-docs", "markdown", args)


#: статическая справка TraceQL (Go ``traceQLDocs`` — выгрузка дословная)
BASIC_DOC = r"""# TraceQL: Basic Filters

TraceQL queries select spans from traces. Every query starts with `{}` (match all spans) and adds conditions inside the braces.

## Attribute Filters
- Span attributes: `{ span.http.method = \"GET\" }`
- Resource attributes: `{ resource.service.name = \"frontend\" }`
- Intrinsics: `{ name = \"HTTP GET\" }`, `{ duration > 100ms }`, `{ status = error }`, `{ kind = server }`
- Nested: `{ span.http.request.header.x-custom = \"value\" }`

## Operators
- Comparison: `=`, `!=`, `>`, `>=`, `<`, `<=`, `=~` (regex), `!~`
- Logical: `&&` (AND within a spanset), `||` (OR, alternative spansets)
- String: `=~\"regex\"`, `!~\"regex\"`

## Combining Conditions
- AND (same span): `{ span.http.method = \"GET\" && status = error }`
- OR (either match): `{ span.http.method = \"GET\" } || { span.http.method = \"POST\" }`
- Pipeline: `{ status = error } | count() > 2`

## Duration Filters
- `{ duration > 500ms }`
- `{ duration >= 1s && duration < 5s }`
- Units: `ns`, `us`/`µs`, `ms`, `s`, `m`, `h`

## Status Filters
- `{ status = ok }`, `{ status = error }`, `{ status = unset }`
- Status message: `{ statusMessage =~ \".*timeout.*\" }`

## Typed Values
- String: `\"value\"` (double quotes required)
- Integer: `200`, `-1`
- Float: `1.5`
- Duration: `100ms`, `2s`
- Status: `ok`, `error`, `unset`"""

AGGREGATES_DOC = r"""# TraceQL: Aggregates and Grouping

Aggregate functions operate on spansets (groups of spans within a trace) and return scalar values. Use them in pipelines after a spanset selector.

## Aggregate Functions
- `count()` — number of matching spans
- `avg(field)` — average of a numeric field (e.g. `avg(duration)`)
- `min(field)` — minimum value
- `max(field)` — maximum value
- `sum(field)` — sum of values

## Pipeline Syntax
Aggregates are used in pipelines with `|`:
- `{ status = error } | count() > 5` — traces with more than 5 error spans
- `{ } | avg(duration) > 500ms` — traces whose spans average over 500ms
- `{ name = \"HTTP GET\" } | max(duration) > 2s` — traces with a slow GET span

## Grouping with by()
`by()` groups spans before aggregation:
- `{ } | count() by(resource.service.name) > 10` — services with >10 spans
- `{ } | avg(duration) by(span.http.method)` — average duration per HTTP method

## Coalesce
`coalesce()` merges sibling spansets after `by()`:
- `{ } | count() by(resource.service.name) | coalesce() | count() > 3`

## Select
`select()` picks specific fields to include in results:
- `{ duration > 1s } | select(span.http.url, resource.service.name)`"""

STRUCTURAL_DOC = r"""# TraceQL: Structural Operators

Structural operators query relationships between spans. The result is always the right-hand spanset.

## Child (>>)
The right-hand spans are direct children of the left-hand spans:
- `{ resource.service.name = \"frontend\" } >> { resource.service.name = \"backend\" }` — backend spans directly called by frontend

## Parent (<<)
The right-hand spans are direct parents of the left-hand spans:
- `{ resource.service.name = \"database\" } << { resource.service.name = \"backend\" }` — backend spans that are parents of database spans

## Descendant (>>)
`>>` matches only direct parent-child. To match across multiple levels, use a pipeline or nest structural operators:
- `{ resource.service.name = \"gateway\" } >> { } >> { status = error }` — error spans two levels below gateway

## Sibling (~)
Match spans that share the same parent:
- `{ span.http.method = \"GET\" } ~ { span.http.method = \"POST\" }` — GET and POST siblings

## Combining with Conditions
Structural queries can include attribute filters on both sides:
- `{ resource.service.name = \"frontend\" && span.http.method = \"GET\" } >> { status = error && duration > 500ms }`

## Negation with !
Negate structural operators:
- `{ resource.service.name = \"frontend\" } !>> { status = error }` — frontend spans with no direct error children
- `{ } !<< { status = error }` — spans that are not parents of error spans"""

METRICS_DOC = r"""# TraceQL: Metrics Queries

TraceQL metrics queries compute aggregate time series from trace data. They use a different endpoint than search queries.

## Functions
- `rate()` — spans per second matching the selector
- `count_over_time()` — total count of matching spans per interval
- `min_over_time(field)` — minimum value per interval
- `max_over_time(field)` — maximum value per interval
- `avg_over_time(field)` — average value per interval
- `quantile_over_time(field, quantile)` — quantile value per interval (0.0-1.0)
- `histogram_over_time(field)` — histogram buckets per interval

## Basic Examples
- `{ } | rate()` — total span throughput
- `{ status = error } | rate()` — error rate
- `{ } | avg_over_time(duration)` — average span duration over time
- `{ } | quantile_over_time(duration, 0.95)` — p95 latency
- `{ resource.service.name = \"frontend\" } | count_over_time()` — frontend span count

## Grouping with by()
- `{ } | rate() by(resource.service.name)` — throughput per service
- `{ } | quantile_over_time(duration, 0.99) by(span.http.method)` — p99 per HTTP method

## Query Types
- **Range queries** (default): return time series data points, one per interval across the time range
- **Instant queries**: return a single value at the end of the time range; keep the window under 15 minutes to avoid timeouts

## Tips
- Metrics queries scan all matching spans, so narrow your selector for performance
- Use `rate()` rather than `count_over_time()` for comparing across different time ranges
- Combine with grouping for RED metrics: Rate, Errors, Duration"""

# темы: ['aggregates', 'basic', 'metrics', 'structural']; длины: basic=1227, aggregates=1147, structural=1396, metrics=1544

TRACEQL_DOCS: dict[str, str] = {
    "basic": BASIC_DOC,
    "aggregates": AGGREGATES_DOC,
    "structural": STRUCTURAL_DOC,
    "metrics": METRICS_DOC,
}

HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "searchTempoTraces": search_tempo_traces_handler,
    "queryTempoExceptions": query_tempo_exceptions_handler,
    "queryTempoMetrics": query_tempo_metrics_handler,
    "getTempoTrace": get_tempo_trace_handler,
    "diffTempoTraces": diff_tempo_traces_handler,
    "listTempoAttributeNames": list_tempo_attribute_names_handler,
    "listTempoAttributeValues": list_tempo_attribute_values_handler,
    "getTempoTraceQLDocs": get_tempo_traceql_docs_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
