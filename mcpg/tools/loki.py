"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена loki (домен Go AddLokiTools, 5 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.
"""
from __future__ import annotations

import json

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import json  # noqa: E402
import json  # noqa: E402
import json  # noqa: E402
from typing import Any

from ..core.errors import BackendError  # noqa: E402

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402  (после guard импорта)
from . import _util  # noqa: E402
from datetime import timedelta  # noqa: E402

DOMAIN_GO = 'AddLokiTools'
MODULE = 'loki'

TOOL_COUNT = 5
GO_LOCATIONS = (
    'tools/loki.go' + ':' + '242',
    'tools/loki.go' + ':' + '293',
    'tools/loki.go' + ':' + '956',
    'tools/loki.go' + ':' + '1123',
    'tools/loki.go' + ':' + '1075',
)


# --- реализация домена# --- константы (порт ``tools/loki.go``) --------------------------------------

#: лимит тела ответа Go (``defaultResponseLimitBytes``)
MAX_BODY_BYTES = 10 * 1024 * 1024
#: заголовок кодирования Loki ≥ 3.0 (Go ``X-Loki-Response-Encoding-Flags``)
ENCODING_FLAGS = {"X-Loki-Response-Encoding-Flags": "categorize-labels"}
#: флаг, по которому в ``values[2]`` приходят structuredMetadata/parsed
CATEGORIZE_FLAG = "categorize-labels"
#: умолчания и потолок лимита лог-строк (Go ``DefaultLokiLogLimit``/``MaxLokiLogLimit``)
DEFAULT_LOG_LIMIT = 10
MAX_LOG_LIMIT = 100
#: допустимые форматы вывода (Go ``queryLokiLogs``: full|compact)
FORMATS = ("", "full", "compact")


class LokiBackend:
    """Прокси datasource Loki (Go ``newLokiClient`` → ``makeRequest``).

    ``get`` возвращает **сырое тело** строкой: формы ответа разбирает домен,
    второй HTTP-конверт не заводится (``_util.grafana_request``).
    """

    def __init__(self, ctx: ToolContext, uid: str, args: dict[str, Any]):
        self.ctx = ctx
        self.uid = uid
        self.args = args

    def _call(self, path: str, params: dict[str, Any]) -> str:
        try:
            resp = _util.grafana_request(
                self.ctx, "GET",
                f"/api/datasources/proxy/uid/{self.uid}{path}",
                params=params or None, args=self.args, what=path,
                extra_headers=ENCODING_FLAGS,
            )
        except BackendError as exc:
            if getattr(exc, "status", None) != 404:
                raise
            # Grafana без datasource-proxy: resources-путь того же API
            resp = _util.grafana_request(
                self.ctx, "GET",
                f"/api/datasources/uid/{self.uid}/resources{path}",
                params=params or None, args=self.args, what=path,
                extra_headers=ENCODING_FLAGS,
            )
        body = resp.text()
        if len(body.encode("utf-8")) > MAX_BODY_BYTES:
            raise _util.ToolError(
                f"loki: ответ превышает лимит {MAX_BODY_BYTES} Б")
        if not body.strip():
            raise _util.ToolError("empty response from Loki API")
        return body.strip()

    def get(self, path: str, params: dict[str, Any] | None = None) -> str:
        return self._call(path, params or {})

    def json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return _util.json_body(_Response(self._call(path, params)))


class _Response:
    """Мини-обёртка тела для ``_util.json_body`` (статус уже проверен запросом)."""

    def __init__(self, text: str):
        self.status = 200
        self.body = text.encode("utf-8")
        self.url = ""

    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


def loki_backend_for_datasource(ctx: ToolContext, uid: str,
                                args: dict[str, Any]) -> LokiBackend:
    """Разрешить datasource (Go ``lokiBackendForDatasource``).

    Ветка VictoriaLogs (LogsQL) — отдельный транспорт и вне порта пакета 3:
    для типа ``victoria-logs`` даём явный отказ, а не молчаливый Loki-путь.
    """
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype == "victoria-logs":
        raise _util.ToolError(
            f"datasource {uid}: VictoriaLogs (LogsQL) не портирована — "
            "домен loki обслуживает нативные Loki datasources")
    return LokiBackend(ctx, uid, args)


def enforce_log_limit(requested: int) -> int:
    """Границы лимита лог-строк (Go ``enforceLogLimit``)."""
    if requested <= 0:
        return DEFAULT_LOG_LIMIT
    return min(requested, MAX_LOG_LIMIT)


def _nanos(start: str, end: str) -> dict[str, str]:
    """Окно в наносекундах — ЕДИНСТВЕННЫЙ разбор времени домена (``_util``)."""
    return _util.tempo_time_bounds(start, end, unit="n")


def _rfc3339_bounds(start: str, end: str) -> dict[str, str]:
    """Окно для ``/labels``: Go ``fetchData`` шлёт время **как есть** (RFC3339),
    умолчания — ``now-1h``/``now`` (``getDefaultTimeRange``). Нормализация —
    тем же ``_util.parse_time_param``; вывода эпохи здесь нет."""
    base = _util.now_utc()
    out = {}
    for key, raw, is_end in (("start", start, False), ("end", end, True)):
        if raw:
            try:
                dt = _util.parse_time_param(raw, now=base, is_end=is_end)
            except _util.TimeParseError as exc:
                raise _util.ToolError(f"invalid {key} time: {exc}") from exc
        else:
            dt = base - _util.timedelta(hours=1) if not is_end else base
        out[key] = _util._format_go_time(dt)
    return out


def _fetch_labels(backend: LokiBackend, path: str, matcher: str,
                  start: str, end: str) -> list[str]:
    """Go ``fetchData``: матчер → ``query``, время — RFC3339; ``status != success`` — ошибка."""
    bounds = _rfc3339_bounds(start, end)
    params: dict[str, Any] = {}
    if matcher:
        params["query"] = matcher
    params["start"] = bounds["start"]
    params["end"] = bounds["end"]
    data = backend.json(path, params)
    if not isinstance(data, dict) or data.get("status") != "success":
        raise _util.ToolError(
            f"loki API returned unexpected response format: {json.dumps(data)[:300]}")
    values = data.get("data")
    if not values:
        return []
    return [str(v) for v in values]


# --- query(_range): форма streams / vector / matrix ---------------------------


def parse_loki_query_response(response: Any) -> tuple[list[dict[str, Any]], str]:
    """Go ``parseLokiQueryResponse`` → ``(entries, resultType)``."""
    if not isinstance(response, dict):
        raise _util.ToolError("loki: ответ не является объектом")
    if response.get("status") != "success":
        raise _util.ToolError(
            f"loki API returned unexpected response format: {json.dumps(response)[:300]}")
    data = response.get("data") or {}
    rtype = str(data.get("resultType") or "")
    raw = data.get("result")
    flags = data.get("encodingFlags") or []
    entries: list[dict[str, Any]] = []

    if rtype == "streams":
        categorized = CATEGORIZE_FLAG in flags
        for stream in raw or []:
            labels = dict(stream.get("stream") or {})
            for value in stream.get("values") or []:
                if not isinstance(value, list) or len(value) < 2:
                    continue
                entry: dict[str, Any] = {"timestamp": str(value[0]),
                                         "line": value[1], "labels": labels}
                if categorized and len(value) >= 3:
                    cats = value[2] or {}
                    if isinstance(cats, dict):
                        if cats.get("structuredMetadata"):
                            entry["structuredMetadata"] = cats["structuredMetadata"]
                        if cats.get("parsed"):
                            entry["parsed"] = cats["parsed"]
                entries.append(entry)
    elif rtype == "vector":
        for sample in raw or []:
            value = sample.get("value") or []
            if len(value) < 2:
                continue
            try:
                ts = "%.3f" % float(value[0])
                val = float(value[1])
            except (TypeError, ValueError):
                continue
            entries.append({"timestamp": ts, "value": val,
                            "labels": dict(sample.get("metric") or {})})
    elif rtype == "matrix":
        for sample in raw or []:
            points = []
            for value in sample.get("values") or []:
                if not isinstance(value, list) or len(value) < 2:
                    continue
                try:
                    points.append({"timestamp": "%.3f" % float(value[0]),
                                   "value": float(value[1])})
                except (TypeError, ValueError):
                    continue
            if points:
                entries.append({"values": points,
                                "labels": dict(sample.get("metric") or {})})
    else:
        raise _util.ToolError(f"unsupported result type: {rtype}")
    return entries, rtype


def _labels_key(labels: dict[str, str]) -> str:
    """Стабильный ключ набора меток (Go ``labelsKey``)."""
    return "\x00".join(f"{k}={labels[k]}" for k in sorted(labels))


def _varying_only(current: dict[str, str], constant: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in current.items() if constant.get(k) != v}


def partition_constant(entries: list[dict[str, Any]]) -> tuple[dict, dict]:
    """Ключи, постоянные во всех строках потока (Go ``partitionConstant``).

    ``pruneChanged`` Go убирает из заголовка ключ, которого нет в очередной
    строке — здесь это эквивалентно «ключ есть во ВСЕХ строках и совпадает».
    """
    cat, parsed = {}, {}
    for entry in entries:
        cat = dict(entry.get("structuredMetadata") or {})
        parsed = dict(entry.get("parsed") or {})
        break
    for entry in entries[1:]:
        meta = entry.get("structuredMetadata") or {}
        pars = entry.get("parsed") or {}
        cat = {k: v for k, v in cat.items() if meta.get(k) == v}
        parsed = {k: v for k, v in parsed.items() if pars.get(k) == v}
    return cat, parsed


def compact_log_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Go ``compactLogEntries``: строки группируются по набору меток (порядок — первый)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for entry in entries:
        key = _labels_key(entry.get("labels") or {})
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(entry)
    out = []
    for key in order:
        items = groups[key]
        const_cat, const_parsed = partition_constant(items)
        stream: dict[str, Any] = {"labels": items[0].get("labels") or {}}
        if const_cat:
            stream["structuredMetadata"] = const_cat
        if const_parsed:
            stream["parsed"] = const_parsed
        lines = []
        for entry in items:
            line: dict[str, Any] = {"timestamp": entry["timestamp"], "line": entry["line"]}
            meta = _varying_only(entry.get("structuredMetadata") or {}, const_cat)
            pars = _varying_only(entry.get("parsed") or {}, const_parsed)
            if meta:
                line["structuredMetadata"] = meta
            if pars:
                line["parsed"] = pars
            lines.append(line)
        stream["lines"] = lines
        out.append(stream)
    return out


def _total_lines_scanned(response: Any) -> int | None:
    """``data.stats.summary.totalLinesProcessed`` (``None`` — статистики нет)."""
    try:
        return int(response["data"]["stats"]["summary"]["totalLinesProcessed"])
    except (KeyError, TypeError, ValueError):
        return None


def _query_response(backend: LokiBackend, logql: str, query_type: str,
                    start: str, end: str, limit: int, direction: str,
                    step_seconds: int) -> Any:
    """Go ``fetchQuery``: ``/query`` (instant, ``time`` в нано) или ``/query_range``."""
    if query_type == "instant":
        params: dict[str, Any] = {"query": logql}
        anchor = end or start
        if anchor:
            try:
                dt = _util.parse_time_param(anchor, is_end=True)
            except _util.TimeParseError as exc:
                raise _util.ToolError(f"parsing query time: {exc}") from exc
            params["time"] = _util.epoch_nanos(dt)
        return backend.json("/loki/api/v1/query", params)
    params = {"query": logql, **_nanos(start, end)}
    if limit > 0:
        params["limit"] = str(limit)
    if direction:
        params["direction"] = direction
    if step_seconds > 0:
        params["step"] = str(step_seconds)
    return backend.json("/loki/api/v1/query_range", params)


# --- обработчики (ключ — имя Go-обработчика) ----------------------------------


def list_loki_label_names_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    backend = loki_backend_for_datasource(ctx, str(args.get("datasourceUid") or ""), args)
    items = _fetch_labels(backend, "/loki/api/v1/labels",
                          str(args.get("matcher") or ""),
                          str(args.get("startRfc3339") or ""),
                          str(args.get("endRfc3339") or ""))
    return _util.list_result("data", items, args).to_mcp()


def list_loki_label_values_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    name = str(args.get("labelName") or "")
    if not name:
        raise _util.ToolError("labelName is required")
    backend = loki_backend_for_datasource(ctx, str(args.get("datasourceUid") or ""), args)
    path = f"/loki/api/v1/label/{name}/values"
    items = _fetch_labels(backend, path, str(args.get("matcher") or ""),
                          str(args.get("startRfc3339") or ""),
                          str(args.get("endRfc3339") or ""))
    return _util.list_result("data", items, args).to_mcp()


def query_loki_logs_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    logql = str(args.get("logql") or "")
    if not logql.strip():
        raise _util.ToolError("logql is required")
    fmt = str(args.get("format") or "").strip().lower()
    if fmt not in FORMATS:
        raise _util.ToolError(
            f"invalid format {args.get('format')!r}: must be 'full' or 'compact'")
    query_type = str(args.get("queryType") or "")
    start = str(args.get("startRfc3339") or "")
    end = str(args.get("endRfc3339") or "")
    # умолчания окна: range → «последний час», instant → как передано.
    # Окно здесь — ISO-строки `_util._format_go_time`; перевод в нано — ТОЛЬКО
    # в `_query_response` (`_nanos`): второй разбор времени не заводится.
    window = _rfc3339_bounds(start, end)
    used_default = query_type != "instant" and not start and not end
    start, end = window["start"], window["end"]
    limit = enforce_log_limit(int(args.get("limit") or 0))
    direction = str(args.get("direction") or "") or "backward"
    step = int(args.get("stepSeconds") or 0)
    backend = loki_backend_for_datasource(ctx, str(args.get("datasourceUid") or ""), args)
    response = _query_response(backend, logql, query_type, start, end,
                               limit + 1, direction, step)
    entries, rtype = parse_loki_query_response(response)
    truncated = False
    if rtype == "streams":
        truncated = len(entries) > limit
        if truncated:
            entries = entries[:limit]
    win = _nanos(start, end)
    out: dict[str, Any] = {
        "data": entries,
        "metadata": {
            "linesReturned": len(entries),
            "maxLinesAllowed": limit,
            "resultsTruncated": truncated,
            "totalLinesScanned": _total_lines_scanned(response),
        },
    }
    out["metadata"]["startTime"] = win["start"]
    out["metadata"]["endTime"] = win["end"]
    if not entries:
        out["hints"] = {
            "summary": "No log entries matched the query in the requested time range.",
            "possibleCauses": ["stream selector too narrow",
                               "no data in the time range"],
            "suggestedActions": ["widen startRfc3339/endRfc3339",
                                 "relax the stream selector"],
        }
    elif used_default:
        out["hints"] = {
            "summary": "This query used the default 1-hour lookback window because "
                       "startRfc3339 and endRfc3339 were not provided.",
            "possibleCauses": [],
            "suggestedActions": ["If results seem incomplete or you need data from a "
                                 "wider time range, provide explicit startRfc3339 and "
                                 "endRfc3339 parameters."],
        }
    if fmt == "compact" and rtype == "streams":
        out["streams"] = compact_log_entries(entries)
        out["data"] = []
    if not out.get("streams"):
        out.pop("streams", None)
    return _util.ok(out, args).to_mcp()


def query_loki_stats_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    logql = str(args.get("logql") or "")
    if not logql.strip():
        raise _util.ToolError("logql is required")
    backend = loki_backend_for_datasource(ctx, str(args.get("datasourceUid") or ""), args)
    params = {"query": logql,
              **_nanos(str(args.get("startRfc3339") or ""),
                       str(args.get("endRfc3339") or ""))}
    stats = backend.json("/loki/api/v1/index/stats", params)
    if not isinstance(stats, dict):
        raise _util.ToolError("loki stats: ответ не является объектом")
    return _util.ok(stats, args).to_mcp()


def query_loki_patterns_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    logql = str(args.get("logql") or "")
    if not logql.strip():
        raise _util.ToolError("logql is required")
    backend = loki_backend_for_datasource(ctx, str(args.get("datasourceUid") or ""), args)
    params: dict[str, Any] = {"query": logql,
                              **_nanos(str(args.get("startRfc3339") or ""),
                                       str(args.get("endRfc3339") or ""))}
    step = str(args.get("step") or "")
    if step:
        params["step"] = step
    response = backend.json("/loki/api/v1/patterns", params)
    if not isinstance(response, dict) or response.get("status") != "success":
        raise _util.ToolError(
            f"loki API returned unexpected response format: {json.dumps(response)[:300]}")
    data = response.get("data") or []
    items = []
    for item in data:
        total = 0
        for sample in item.get("samples") or []:
            if isinstance(sample, list) and len(sample) >= 2:
                total += int(sample[1])
        items.append({"pattern": item.get("pattern", ""), "totalCount": total})
    return _util.list_result("data", items, args).to_mcp()


HANDLERS: dict[str, Any] = {
    "listLokiLabelNames": list_loki_label_names_handler,
    "listLokiLabelValues": list_loki_label_values_handler,
    "queryLokiLogs": query_loki_logs_handler,
    "queryLokiStats": query_loki_stats_handler,
    "queryLokiPatterns": query_loki_patterns_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
