"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена graphite (домен Go AddGraphiteTools, 4 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/graphite.go`` — render API (``/render``), дерево метрик
(``/metrics/find``), теги (``/tags``) и плотность данных (``computeSeriesDensity``)
через прокси datasource. Как и в Go, запрос идёт в ``/api/datasources/proxy/uid/<uid>``
(ресурсный путь ``/resources`` — резервный маршрут транспорта при 404 прокси).
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import json
from datetime import datetime, timezone
from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddGraphiteTools'
MODULE = 'graphite'

TOOL_COUNT = 4
GO_LOCATIONS = (
    'tools/graphite.go' + ':' + '321',
    'tools/graphite.go' + ':' + '371',
    'tools/graphite.go' + ':' + '243',
    'tools/graphite.go' + ':' + '513',
)

#: тип datasource, поддерживаемый доменом (Go ``GraphiteDatasourceType``)
GRAPHITE_DATASOURCE_TYPE = "graphite"

#: подсказка пустого результата (Go ``getGraphiteCauses`` / ``getGraphiteActions``)
EMPTY_SUMMARY = "The Graphite query returned no metric series for the specified target and time range."
EMPTY_CAUSES = (
    "The target expression may not match any metric paths",
    "No data was recorded for the specified time range",
    "The time range may be outside the data retention period for this metric",
    "Wildcard patterns may not expand to any existing metrics",
)
EMPTY_ACTIONS = (
    "Use list_graphite_metrics to browse and verify the metric path exists",
    "Try a simpler wildcard pattern (e.g. '*') to confirm the top-level namespace",
    "Expand the time range — the metric may have data in a different period",
)


# --- клиент ------------------------------------------------------------------


def graphite_client(ctx: ToolContext, uid: str,
                    args: dict[str, Any] | None = None) -> str:
    """Проверить тип datasource и вернуть базу прокси (порт ``newGraphiteClient``).

    Текст ошибки — дословно Go: ``datasource %s is of type %s, not %s``.
    Ошибка поиска datasource оборачивается как ``creating graphite client: …``.
    """
    if not uid:
        raise _util.ToolError("creating graphite client: datasourceUid is required")
    try:
        ds = _util.datasource(uid, ctx, args)
    except _util.ToolError as exc:
        raise _util.ToolError(f"creating graphite client: {exc}") from exc
    ds_type = str(ds.get("type") or "")
    if ds_type != GRAPHITE_DATASOURCE_TYPE:
        raise _util.ToolError(
            f"creating graphite client: datasource {uid} is of type {ds_type}, "
            f"not {GRAPHITE_DATASOURCE_TYPE}")
    return f"/api/datasources/proxy/uid/{_util.path_escape(uid)}"


def graphite_get(ctx: ToolContext, base: str, path: str,
                 params: dict[str, Any], args: dict[str, Any] | None,
                 what: str) -> Any:
    """GET прокси Graphite (порт ``GraphiteClient.doGet``) с разбором JSON.

    Тексты ошибок Go: ``graphite API returned status %d: %s`` и префикс
    вызывающего (``querying graphite render API: …``).
    """
    resp = _util.grafana_request(ctx, "GET", f"{base}{path}", params=params or None,
                                 args=args, what=what,
                                 extra_headers={"Accept": "application/json"},
                                 accept_status=(400, 401, 403, 404, 405, 409, 422, 429,
                                                500, 502, 503, 504))
    if resp.status != 200:
        body = resp.body.decode("utf-8", errors="replace")[:1024]
        raise _util.ToolError(
            f"{what}: graphite API returned status {resp.status}: {body}")
    raw = resp.body.decode("utf-8", errors="replace")
    try:
        return json.loads(raw) if raw.strip() else None
    except ValueError as exc:
        raise _util.ToolError(f"{what}: разбор ответа Graphite: {exc}") from exc


# --- разбор времени и точек --------------------------------------------------


def parse_graphite_time(text: str) -> str:
    """Порт ``parseGraphiteTime``: ``''``/``now``/``-…`` как есть, RFC3339 → unix с."""
    raw = text or ""
    if raw in ("", "now") or raw.startswith("-"):
        return raw
    try:
        moment = datetime.strptime(raw.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        # неизвестный формат — отдаём как есть, решение за Graphite
        return raw
    return str(int(moment.timestamp()))


def parse_datapoints(raw: Any) -> list[dict[str, Any]]:
    """Порт ``parseGraphiteDatapoints``: ``[value|null, ts]`` → ``{value, timestamp}``.

    Пары короче двух и пары с неразбираемой меткой времени пропускаются (как в Go).
    """
    points: list[dict[str, Any]] = []
    for pair in raw or []:
        if not isinstance(pair, list) or len(pair) < 2:
            continue
        stamp = pair[1]
        if isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
            continue
        value = pair[0]
        if isinstance(value, bool):
            value = None
        elif isinstance(value, (int, float)):
            value = float(value)
        else:
            value = None
        points.append({"value": value, "timestamp": int(stamp)})
    return points


def render_series(raw: Any) -> list[dict[str, Any]]:
    """Список серий render API в форме ``GraphiteSeries`` (``tags`` только непустые)."""
    series: list[dict[str, Any]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        out: dict[str, Any] = {
            "target": item.get("target") or "",
            "datapoints": parse_datapoints(item.get("datapoints")),
        }
        tags = item.get("tags")
        if isinstance(tags, dict) and tags:
            out["tags"] = {str(k): str(v) for k, v in tags.items()}
        series.append(out)
    return series


def query_hints(target: str, from_raw: str, until_raw: str) -> dict[str, Any]:
    """Порт ``GenerateEmptyResultHints`` для Graphite (с условиями на вид запроса)."""
    causes = list(EMPTY_CAUSES)
    if "seriesByTag" in target:
        causes.append("Tag values in seriesByTag() may not match any tagged series")
    if "sumSeries" in target or "averageSeries" in target:
        causes.append("Aggregation functions return no data when the inner target "
                      "matches nothing")
    actions = list(EMPTY_ACTIONS)
    if "seriesByTag" in target:
        actions.append("Use list_graphite_tags to verify tag names and values")
    hints: dict[str, Any] = {
        "summary": EMPTY_SUMMARY,
        "possibleCauses": causes,
        "suggestedActions": actions,
    }
    debug: dict[str, Any] = {}
    start = _rfc3339(from_raw)
    end = _rfc3339(until_raw)
    if start and end:
        debug["timeRange"] = f"{start} to {end}"
    if debug:
        hints["debug"] = debug
    return hints


def _rfc3339(text: str) -> str:
    """RFC3339-строка аргумента как есть (Go разбирает только этот формат для debug)."""
    try:
        moment = datetime.strptime((text or "").replace("Z", "+0000"),
                                   "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return ""
    moment = moment.astimezone(timezone.utc)
    return f"{moment:%Y-%m-%dT%H:%M:%S}Z"


# --- инструменты -------------------------------------------------------------


def query_graphite_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``queryGraphite``: render API, серии точек + подсказки при пустом ответе."""
    base = graphite_client(ctx, str(args.get("datasourceUid") or ""), args)
    target = str(args.get("target") or "")
    from_raw = str(args.get("from") or "") or "-1h"
    until_raw = str(args.get("until") or "") or "now"
    params: dict[str, Any] = {
        "target": target,
        "from": parse_graphite_time(from_raw),
        "until": parse_graphite_time(until_raw),
        "format": "json",
    }
    max_points = int(args.get("maxDataPoints") or 0)
    if max_points > 0:
        params["maxDataPoints"] = str(max_points)
    raw = graphite_get(ctx, base, "/render", params, args,
                       what="querying graphite render API")
    series = render_series(raw)
    payload: dict[str, Any] = {"series": series}
    if not series:
        payload["hints"] = query_hints(target, from_raw, until_raw)
    return _util.ok(payload, args).to_mcp()


def list_graphite_metrics_handler(args: dict[str, Any],
                                  ctx: ToolContext) -> dict[str, Any]:
    """``listGraphiteMetrics``: узлы дерева метрик (``leaf``/``expandable`` — 0/1)."""
    base = graphite_client(ctx, str(args.get("datasourceUid") or ""), args)
    query = str(args.get("query") or "") or "*"
    raw = graphite_get(ctx, base, "/metrics/find", {"query": query}, args,
                       what="listing graphite metrics")
    nodes: list[dict[str, Any]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        nodes.append({
            "id": item.get("id") or "",
            "text": item.get("text") or "",
            "leaf": int(item.get("leaf") or 0) == 1,
            "expandable": int(item.get("expandable") or 0) == 1,
        })
    return _util.ok({"metrics": nodes}, args).to_mcp()


def list_graphite_tags_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``listGraphiteTags``: имена тегов с фильтром по префиксу (и на клиенте)."""
    base = graphite_client(ctx, str(args.get("datasourceUid") or ""), args)
    prefix = str(args.get("prefix") or "")
    params = {"tagPrefix": prefix} if prefix else {}
    raw = graphite_get(ctx, base, "/tags", params, args, what="listing graphite tags")
    tags = [str(item.get("tag") or "") for item in (raw or [])
            if isinstance(item, dict) and (not prefix or str(item.get("tag") or "").startswith(prefix))]
    return _util.ok({"tags": tags}, args).to_mcp()


def series_density(target: str, points: list[dict[str, Any]]) -> dict[str, Any]:
    """Порт ``computeSeriesDensity``: fillRatio, разрывы, интервал записи."""
    total = len(points)
    step = 0
    if total >= 2:
        delta = int(points[1]["timestamp"]) - int(points[0]["timestamp"])
        if delta > 0:
            step = delta
    non_null = 0
    last_seen: int | None = None
    current_gap = longest_gap = 0
    for point in points:
        if point.get("value") is not None:
            non_null += 1
            last_seen = int(point["timestamp"])
            current_gap = 0
        else:
            current_gap += 1
            longest_gap = max(longest_gap, current_gap)
    fill_ratio = (non_null / total) if total else 0.0
    return {
        "target": target,
        "fillRatio": fill_ratio,
        "totalPoints": total,
        "nonNullPoints": non_null,
        "lastSeen": last_seen,
        "longestGap": int(longest_gap) * step,
        "estimatedInterval": step,
    }


def query_graphite_density_handler(args: dict[str, Any],
                                   ctx: ToolContext) -> dict[str, Any]:
    """``queryGraphiteDensity``: статистика плотности по каждой серии."""
    base = graphite_client(ctx, str(args.get("datasourceUid") or ""), args)
    target = str(args.get("target") or "")
    from_value = parse_graphite_time(str(args.get("from") or "")) or "-1h"
    until_value = parse_graphite_time(str(args.get("until") or "")) or "now"
    params = {"target": target, "from": from_value, "until": until_value, "format": "json"}
    raw = graphite_get(ctx, base, "/render", params, args,
                       what="querying graphite render API")
    series: list[dict[str, Any]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        points = parse_datapoints(item.get("datapoints"))
        series.append(series_density(str(item.get("target") or ""), points))
    return _util.ok({"series": series}, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "queryGraphite": query_graphite_handler,
    "listGraphiteMetrics": list_graphite_metrics_handler,
    "listGraphiteTags": list_graphite_tags_handler,
    "queryGraphiteDensity": query_graphite_density_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
