"""Домен prometheus (Go ``AddPrometheusTools``, 6 инструментов, все read) — З-3в.

Порт ``tools/prometheus.go`` + ``tools/prom_backend.go`` + ``tools/hints.go``.
Поверхность — только примитивы ``_util`` (K3-4 в чистом виде):

* время — ``_util.parse_time_param`` / ``_util.prom_time`` (тот же разбор
  ``gtime.ParseFrom/ParseTo``, что у всех доменов с ``startTime``/``endTime``);
* формы рядов и легенды — ``_util.prom_result_type`` / ``prom_series_items`` /
  ``prom_series_points`` / ``prom_metric`` / ``prom_legend``;
* селекторы ``matches`` — ``_util.prom_selector`` (Go ``Selector.String()``);
* конверт — ``_util.ok(...).to_mcp()``, ошибки бэкенда — ``_util.grafana_request``.

Второго формата времени и второго конверта здесь нет: понадобились бы —
это был бы дефект ``_util``, а не повод копировать разбор (отчёт З-3в §2.4).

Имена инструментов в коде не встречаются (S-9): связь «контракт ↔ реализация» —
по имени Go-обработчика в ``HANDLERS``. Заголовок модуля и ``GO_LOCATIONS``
принадлежат генератору ``scripts/gen_tools.py`` (проверяется ``--check``).
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import re
from dataclasses import dataclass
from typing import Any, Callable

from ..core.context import ToolContext
from . import _util

DOMAIN_GO = 'AddPrometheusTools'
MODULE = 'prometheus'

TOOL_COUNT = 6
GO_LOCATIONS = (
    'tools/prometheus.go' + ':' + '471',
    'tools/prometheus.go' + ':' + '531',
    'tools/prometheus.go' + ':' + '56',
    'tools/prometheus.go' + ':' + '365',
    'tools/prometheus.go' + ':' + '288',
    'tools/prometheus.go' + ':' + '684',
)

#: лимит имён метрик (Go ``maxPrometheusMetricNames``)
MAX_METRIC_NAMES = 10_000
#: бюджет структурной копии результата (Go ``maxMetricsViewBytes``)
MAX_METRICS_VIEW_BYTES = 1 << 20

#: причины/действия пустого результата — дословно Go ``hints.go`` (prometheus)
_PROM_CAUSES = (
    "The metric may not exist in this Prometheus instance",
    "The label selectors may not match any time series",
    "The time range may be outside when the metric was being scraped",
    "The scrape target may be down or not configured",
)
_PROM_ACTIONS = (
    "Use list_prometheus_metric_names to verify the metric exists",
    "Use list_prometheus_label_values to check available label values",
    "Try expanding the time range to see if data exists in a different period",
    "Verify the scrape target health in Prometheus",
)
_NAN_RE = re.compile(r"^[-+]?[Nn]a[Nn]$")


# --- backend: Prometheus-совместимая datasource через прокси Grafana ----------


@dataclass
class PromBackend:
    """Обёртка над datasource proxy (Go ``prometheusBackend``, упрощённо)."""

    ctx: ToolContext
    uid: str
    args: dict[str, Any]

    def _call(self, method: str, path: str, params: dict[str, Any] | None,
              body: Any) -> Any:
        resp = _util.grafana_request(
            self.ctx, method, f"/api/datasources/uid/{self.uid}/resources{path}",
            params=params or None, json_payload=body,
            args=self.args, what=path,
        )
        payload = _util.json_body(resp)
        if isinstance(payload, dict) and (payload.get("errorType") or payload.get("error")):
            raise _util.ToolError(
                f"{payload.get('errorType') or 'error'}: {payload.get('error') or ''}")
        return payload

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """GET-запрос API Prometheus через прокси (``api.DefaultRoundTripper``)."""
        return self._call("GET", path, params, None)

    def label_values(self, label: str, matchers: list[str], start: str, end: str,
                     limit: int | None = None) -> list[str]:
        params: dict[str, Any] = {}
        if matchers:
            params["match[]"] = matchers
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        if limit is not None:
            params["limit"] = limit
        payload = self.get("/api/v1/label/" + label + "/values", params)
        return [str(v) for v in _data_list(payload)]

    def label_names(self, matchers: list[str], start: str, end: str) -> list[str]:
        """``/api/v1/labels`` — имена меток (Go ``LabelNames``)."""
        params: dict[str, Any] = {}
        if matchers:
            params["match[]"] = matchers
        if start:
            params["start"] = start
        if end:
            params["end"] = end
        payload = self.get("/api/v1/labels", params)
        return [str(v) for v in _data_list(payload)]

    def query(self, expr: str, query_type: str, start: str, end: str,
              step_s: int) -> tuple[Any, list[str]]:
        """Диапазон или мгновенный запрос (Go ``Query``): ``(data-конверт, warnings)``."""
        if query_type == "range":
            payload = self.get("/api/v1/query_range",
                               {"query": expr, "start": start, "end": end,
                                "step": f"{step_s}s"})
        else:
            payload = self.get("/api/v1/query", {"query": expr, "time": end})
        body = payload if isinstance(payload, dict) else {}
        warnings = body.get("warnings") or []
        data = body.get("data", body)
        return data, [str(w) for w in warnings]

    def metadata(self, metric: str, limit: int,
                 limit_per_metric: int | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if metric:
            params["metric"] = metric
        if limit_per_metric:
            params["limit_per_metric"] = limit_per_metric
        payload = self.get("/api/v1/metadata", params)
        data = payload.get("data") if isinstance(payload, dict) else payload
        return data if isinstance(data, dict) else {}


def _data_list(payload: Any) -> list[Any]:
    """``data`` из конверта Prometheus API (или сам список)."""
    if isinstance(payload, dict):
        data = payload.get("data")
        return data if isinstance(data, list) else []
    return payload if isinstance(payload, list) else []


def _backend(args: dict[str, Any], ctx: ToolContext) -> PromBackend:
    """Разрешить datasource (Go ``backendForDatasource``, упрощённо).

    ``tempo`` — не Prometheus-совместимый (текст Go); все запросы к API
    Prometheus идут GET'ом, поэтому режим запроса отдельно не проверяется.
    """
    uid = str(args.get("datasourceUid") or "")
    if not uid:
        raise _util.ToolError("datasourceUid is required")
    ds = _util.datasource(uid, ctx, args)
    dtype = str(ds.get("type") or "")
    if dtype == "tempo":
        raise _util.ToolError(
            f'datasource {uid} is of type "tempo", which is not a supported '
            f'Prometheus-compatible datasource')
    return PromBackend(ctx=ctx, uid=uid, args=args)


# --- время (общий примитив ``_util``) ----------------------------------------


def _parse_time(text: str, *, is_end: bool = False) -> Any:
    """Разбор времени через ``_util`` с текстом ошибки Go (``parsing … time``).

    Нулевое значение (``datetime.min``, Go ``time.Time{}``) — «времени нет»:
    в подсказки оно не попадает и в параметры запроса не уходит.
    """
    try:
        value = _util.parse_time_param(text, is_end=is_end)
    except _util.TimeParseError as exc:
        raise _util.ToolError(
            f"parsing {'end' if is_end else 'start'} time: {exc}") from exc
    return None if value is None else value


# --- пустота и подсказки (Go ``isPrometheusResultEmpty`` / ``…OrNaN``) --------


def _is_empty(value: Any) -> bool:
    """Go ``isPrometheusResultEmpty``: пустые matrix/vector/string → ``True``."""
    kind = _util.prom_result_type(value)
    if kind in ("matrix", "vector"):
        return len(_util.prom_series_items(value)) == 0
    if kind == "string":
        items = _util.prom_series_items(value)
        return not items or not str(_util.prom_series_points(items[0])[0][1])
    return not isinstance(value, dict)


def _is_empty_or_nan(value: Any) -> bool:
    """Go ``isPrometheusResultEmptyOrNaN``: пусто либо все точки ``NaN``."""
    if _is_empty(value):
        return True
    if _util.prom_result_type(value) not in ("matrix", "vector"):
        return False
    for item in _util.prom_series_items(value):
        for point in _util.prom_series_points(item):
            if len(point) > 1 and not _NAN_RE.match(str(point[1])):
                return False
    return True


def empty_result_hints(expr: str, start: Any, end: Any) -> dict[str, Any]:
    """Подсказки пустого результата (Go ``GenerateEmptyResultHints``, prometheus)."""
    causes = list(_PROM_CAUSES)
    if "rate(" in expr or "irate(" in expr:
        causes.append(
            "Rate functions require at least two data points within the range vector window")
    if "histogram_quantile" in expr:
        causes.append("Histogram quantile requires histogram buckets (le labels) to be present")
    actions = list(_PROM_ACTIONS)
    if "{" in expr and "}" in expr:
        actions.append("Try removing or simplifying label matchers to broaden the search")
    hints: dict[str, Any] = {
        "summary": "The Prometheus query returned no data for the specified time range.",
        "possibleCauses": causes,
        "suggestedActions": actions,
    }
    if end is not None:
        # Go печатает обе границы; у мгновенного запроса start — нулевое время
        zero = "0001-01-01T00:00:00Z" if start is None else _util.prom_time(start)
        hints["debug"] = {"timeRange": f"{zero} to {_util.prom_time(end)}"}
    return hints


# --- запросы -----------------------------------------------------------------


def _query_window(args: dict[str, Any]) -> tuple[str, Any, Any, int]:
    """Валидация и разбор параметров (Go ``queryPrometheusWithWarnings``)."""
    end_raw = str(args.get("endTime") or "")
    if not end_raw.strip():
        raise _util.ToolError("endTime is required")
    query_type = str(args.get("queryType") or "") or "range"
    end = _parse_time(end_raw, is_end=True)
    start = None
    step = int(args.get("stepSeconds") or 0)
    if query_type == "range":
        if step == 0:
            raise _util.ToolError(
                "stepSeconds must be provided when queryType is 'range'")
        start_raw = str(args.get("startTime") or "")
        if not start_raw.strip():
            raise _util.ToolError(
                "startTime must be provided when queryType is 'range'")
        start = _parse_time(start_raw)
    elif query_type != "instant":
        raise _util.ToolError(f"invalid query type: {query_type}")
    return query_type, start, end, step


def run_query(args: dict[str, Any], ctx: ToolContext) -> tuple[Any, Any, Any, list[str]]:
    """Выполнить запрос домена: ``(данные, start, end, warnings)``."""
    query_type, start, end, step = _query_window(args)
    data, warnings = _backend(args, ctx).query(
        str(args.get("expr") or ""), query_type,
        _util.prom_time(start), _util.prom_time(end), step)
    return data, start, end, warnings


def query_prometheus_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Запрос по Go-обработчику ``queryPrometheusForApp`` (тело ``QueryPrometheusResult``)."""
    data, start, end, warnings = run_query(args, ctx)
    body: dict[str, Any] = {"data": data}
    if _is_empty(data):
        body["hints"] = empty_result_hints(str(args.get("expr") or ""), start, end)
    if warnings:
        body["warnings"] = warnings
    return _util.ok(body, args).to_mcp()


def query_prometheus_histogram_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryPrometheusHistogram``: строит ``histogram_quantile`` и исполняет диапазон."""
    percentile = float(args.get("percentile") or 0)
    if percentile < 0 or percentile > 100:
        raise _util.ToolError(f"percentile must be between 0 and 100, got {percentile:g}")
    rate_interval = str(args.get("rateInterval") or "") or "5m"
    selector = str(args.get("labels") or "")
    metric = str(args.get("metric") or "")
    quantile = percentile / 100.0
    if selector:
        expr = (f"histogram_quantile({quantile:g}, "
                f"sum(rate({metric}_bucket{{{selector}}}[{rate_interval}])) by (le))")
    else:
        expr = (f"histogram_quantile({quantile:g}, "
                f"sum(rate({metric}_bucket[{rate_interval}])) by (le))")
    inner: dict[str, Any] = {
        **args,
        "expr": expr,
        "startTime": str(args.get("startTime") or "") or "now-1h",
        "endTime": str(args.get("endTime") or "") or "now",
        "stepSeconds": int(args.get("stepSeconds") or 0) or 60,
        "queryType": "range",
    }
    data, _start, _end, _warnings = run_query(inner, ctx)
    body: dict[str, Any] = {"result": data, "query": expr}
    if _is_empty_or_nan(data):
        body["hints"] = [
            "No data found or result is NaN. Possible reasons:",
            "- Histogram metric may not exist - use list_prometheus_metric_names with regex='.*_bucket$'",
            "- Label selector may not match any series - verify labels with list_prometheus_label_values",
            "- Time range may have no data - try extending with startTime",
            "- Metric may not be a histogram (missing _bucket suffix)",
        ]
    return _util.ok(body, args).to_mcp()


# --- списки метрик и меток ---------------------------------------------------


def list_metric_names_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listPrometheusMetricNames``: regex + пагинация ``page*limit`` (серверный лимит)."""
    limit = int(args.get("limit") or 0) or 10
    page = int(args.get("page") or 0) or 1
    if limit < 1 or page < 1:
        raise _util.ToolError("limit and page must be positive")
    if page > MAX_METRIC_NAMES // limit:
        raise _util.ToolError(
            f"page * limit must not exceed {MAX_METRIC_NAMES}; reduce page or limit")
    pattern = str(args.get("regex") or "")
    matchers: list[str] = []
    if pattern:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise _util.ToolError(f"compiling regex: {exc}") from exc
        # Go: (?s:.*)(?-s:<re>)(?s:.*) + селектор __name__!=""
        wrapped = f"(?s:.*)(?-s:{pattern})(?s:.*)"
        matchers = [f'{{__name__!="",__name__=~"{wrapped}"}}']
    start = _parse_time(str(args.get("startRfc3339") or ""))
    end = _parse_time(str(args.get("endRfc3339") or ""), is_end=True)
    names = _backend(args, ctx).label_values(
        "__name__", matchers, _util.prom_time(start), _util.prom_time(end),
        limit=page * limit)
    begin = page * limit - limit
    items = [] if begin >= len(names) else names[begin:min(page * limit, len(names))]
    return _util.ok(items, args).to_mcp()


def _label_list(args: dict[str, Any], ctx: ToolContext, *, values: bool) -> dict[str, Any]:
    """Общий ход ``listPrometheusLabelNames``/``…LabelValues`` (разница — имя метки)."""
    limit = int(args.get("limit") or 0) or 100
    start = _parse_time(str(args.get("startRfc3339") or ""))
    end = _parse_time(str(args.get("endRfc3339") or ""), is_end=True)
    matchers = [_util.prom_selector(m) for m in (args.get("matches") or [])]
    backend = _backend(args, ctx)
    if values:
        label = str(args.get("labelName") or "")
        if not label:
            raise _util.ToolError("labelName is required")
        found = backend.label_values(
            label, matchers, _util.prom_time(start), _util.prom_time(end))
    else:
        found = backend.label_names(
            matchers, _util.prom_time(start), _util.prom_time(end))
    return _util.ok(_util.truncate_list(found, limit), args).to_mcp()


def list_label_names_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listPrometheusLabelNames``: имена меток с селекторами и окном времени."""
    return _label_list(args, ctx, values=False)


def list_label_values_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listPrometheusLabelValues``: значения указанной метки."""
    return _label_list(args, ctx, values=True)


def list_metric_metadata_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listPrometheusMetricMetadata``: ``/api/v1/metadata`` (лимит по умолчанию 10)."""
    limit = int(args.get("limit") or 0) or 10
    limit_per_metric = int(args.get("limitPerMetric") or 0) or None
    meta = _backend(args, ctx).metadata(
        str(args.get("metric") or ""), limit, limit_per_metric)
    return _util.ok(meta, args).to_mcp()


# --- регистрация -------------------------------------------------------------

HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "listPrometheusLabelNames": list_label_names_handler,
    "listPrometheusLabelValues": list_label_values_handler,
    "listPrometheusMetricMetadata": list_metric_metadata_handler,
    "listPrometheusMetricNames": list_metric_names_handler,
    "queryPrometheusForApp": query_prometheus_handler,
    "queryPrometheusHistogram": query_prometheus_histogram_handler,
}


def register(registry: Any, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику).

    Имена инструментов НЕ дублируются в коде: они читаются из контрактов
    SDD (``mcpg_spec``) через ``_util.register_impls``.
    """
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
