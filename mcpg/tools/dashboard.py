"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена dashboard (домен Go AddDashboardTools, 5 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: чтение дашборда — legacy REST ``/api/dashboards/uid/<uid>``
(``fetchDashboardLegacy``; k8s-путь в порте не используется — клиента k8s нет),
снимок версии — ``/api/dashboards/uid/<uid>/versions/<n>``, список версий —
``/api/dashboards/uid/<uid>/versions`` (оба формата тела: ``{versions:[…]}`` и
голый массив Grafana 11). Разбор полей — порт ``dashboard.go`` /
``dashboard_helpers.go`` / ``dashboard_v2.go`` (v1 classic и v2 elements/layout).
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import json as _json
import re
from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402  (после guard импорта)
from . import _util  # noqa: E402

DOMAIN_GO = 'AddDashboardTools'
MODULE = 'dashboard'

TOOL_COUNT = 5
GO_LOCATIONS = (
    'tools/dashboard.go' + ':' + '893',
    'tools/dashboard.go' + ':' + '987',
    'tools/dashboard.go' + ':' + '1040',
    'tools/dashboard.go' + ':' + '1156',
    'tools/dashboard.go' + ':' + '905',
)

#: поля цели запроса, в которых datasource хранит выражение (Go ``extractQueryExpression``)
QUERY_FIELDS = ("expr", "query", "expression", "rawSql", "rawSQL", "rawQuery", "target")
#: поля структурного (визуального) запроса (Go ``structuredQueryFields``)
STRUCTURED_FIELDS = frozenset((
    "region", "namespace", "metricName", "statistic", "statistics", "dimensions",
    "accountId", "profileTypeId", "labelSelector", "spanSelector", "policy",
    "measurement", "select", "tags", "groupBy", "metrics", "bucketAggs",
    "azureMonitor", "azureLogAnalytics", "azureTraces",
))
#: подмножество, которое говорит, О ЧЁМ запрос (Go ``identifyingQueryFields``)
IDENTIFYING_FIELDS = frozenset((
    "metricName", "profileTypeId", "measurement", "metrics",
    "azureMonitor", "azureLogAnalytics", "azureTraces",
))
#: состояние редактора, его наличие ничего не говорит о запросе (Go ``editorStateFields``)
EDITOR_STATE_FIELDS = frozenset((
    "datasource", "datasourceId", "refId", "hide", "hidden", "key", "id",
    "editorMode", "queryType", "queryMode", "metricQueryType", "metricEditorMode",
    "matchExact", "format", "resultFormat", "instant", "range", "exemplar",
    "legendFormat", "alias", "interval", "intervalMs", "intervalFactor", "maxDataPoints",
))

_VAR_NAME = r"[a-zA-Z_][a-zA-Z0-9_]*"
_RE_DOLLAR_BRACE = re.compile(r"\$\{(" + _VAR_NAME + r")(?::[^}]*)?\}")
_RE_VAR_ANY = re.compile(
    r"\$\{(" + _VAR_NAME + r")(?::[^}]*)?\}|\$(" + _VAR_NAME + r")|\[\[(" + _VAR_NAME + r")\]\]")
_RE_DOUBLE_BRACKET = re.compile(r"\[\[(" + _VAR_NAME + r")\]\]")


# --- безопасное чтение (порт safeGet и родственных) ---------------------------


def safe_get(data: Any, key: str, factory: "Callable[[], Any] | None" = None) -> Any:
    """``safeGet``: значение строго ожидаемого типа, иначе значение по умолчанию.

    Значение по умолчанию — фабрика (``None``-тип в Go): так различаются
    «ключа нет» и «ключ есть, но тип другой». В Go ``safeGet`` с ``T =
    interface{}`` пропускает любое значение; здесь этот случай — ``factory is None``.

    Важно: для ``factory = list``/``dict`` **дефолт — ``None``**, а не пустая
    коллекция. Пустой список — тоже ``list``, и если возвращать его, проверка
    «ключ есть» перестаёт различать отсутствие источника панелей (``panels``
    против legacy ``rows``) от пустого списка: код молча берёт пустую ветку
    (класс «тихий зелёный», замер 09.12: legacy ``rows`` → 0 панелей).
    """
    if factory is None:
        return data.get(key) if isinstance(data, dict) else None
    if factory in (dict, list):
        expected: type = factory
        default: Any = None
    else:
        expected = factory
        default = factory()
    if isinstance(data, dict) and key in data:
        val = data[key]
        if isinstance(val, expected):
            return val
    return default


def safe_string(data: Any, key: str) -> str:
    return safe_get(data, key, str)


def safe_object(data: Any, key: str) -> dict[str, Any] | None:
    return safe_get(data, key, dict)


def safe_array(data: Any, key: str) -> list[Any] | None:
    return safe_get(data, key, list)


def safe_string_slice(data: Any, key: str) -> list[str]:
    arr = safe_array(data, key)
    return [item for item in (arr or []) if isinstance(item, str)]


def safe_int(data: Any, key: str) -> int:
    """``safeInt``: int от float64 (строка «3» int-ом не считается, как в Go)."""
    val = data.get(key) if isinstance(data, dict) else None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    return int(val)


# --- запрос дашборда (порт fetchDashboardLegacy/fetchDashboardVersion) --------


def is_v2_dashboard_json(spec: Any) -> bool:
    """Дашборд в схеме v2: есть ``elements`` или ``layout`` (Go ``isV2DashboardJSON``)."""
    if not isinstance(spec, dict):
        return False
    return "elements" in spec or "layout" in spec


def _load(path: str, ctx: ToolContext, args: dict[str, Any], what: str) -> Any:
    """GET и разбор JSON; текст ошибки бэкенда сохраняется (Go: ``%w``)."""
    resp = _util.grafana_request(ctx, "GET", path, args=args, what=what)
    return _util.json_body(resp)


def fetch_dashboard(uid: str, ctx: ToolContext, args: dict[str, Any],
                    version: int | None = None) -> dict[str, Any]:
    """Загрузить дашборд: ``{spec, meta, apiVersion, isV2}``.

    Без ``version`` — текущая версия (legacy API, тело всегда classic v1);
    с ``version`` — снимок из ``/versions/<n>``. Тексты ошибок — Go-версии.
    """
    if version is not None:
        if version <= 0:
            raise _util.ToolError("version must be a positive integer")
        payload = _load(
            f"/api/dashboards/uid/{_util.path_escape(uid)}/versions/{version}",
            ctx, args, "get dashboard version")
        if not isinstance(payload, dict):
            raise _util.ToolError(
                f"get dashboard version {version} for \"{uid}\": empty response from Grafana")
        spec = payload.get("data")
        if spec is None:
            raise _util.ToolError(
                f"decode dashboard data for version {version} of \"{uid}\": missing dashboard JSON")
        if not isinstance(spec, dict):
            raise _util.ToolError(
                f"decode dashboard data for version {version} of \"{uid}\": "
                f"dashboard JSON is not an object")
        meta = {
            "version": payload.get("version"),
            "createdBy": payload.get("createdBy"),
            "created": payload.get("created"),
        }
        return {"spec": spec, "meta": meta, "apiVersion": "",
                "isV2": is_v2_dashboard_json(spec)}

    try:
        payload = _load(f"/api/dashboards/uid/{_util.path_escape(uid)}",
                        ctx, args, "get dashboard by uid")
    except (_util.BackendError, _util.ToolError) as exc:
        raise _util.ToolError(f"get dashboard by uid {uid}: {exc}") from exc
    if not isinstance(payload, dict):
        raise _util.ToolError(f"get dashboard by uid {uid}: unexpected response")
    spec = payload.get("dashboard")
    if spec is not None and not isinstance(spec, dict):
        spec = None
    meta = payload.get("meta")
    return {
        "spec": spec if isinstance(spec, dict) else None,
        "meta": meta if isinstance(meta, dict) else None,
        "apiVersion": "",
        "isV2": False,
    }


# --- шаблонные переменные (порт dashboard_helpers.go) ------------------------


def _current_value(current: Any) -> str:
    """``current.value``: строка или список (склейка через запятую)."""
    if not isinstance(current, dict):
        return ""
    val = current.get("value")
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        return ",".join(item for item in val if isinstance(item, str))
    return ""


def extract_dashboard_variables(db: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Переменные v1 (``templating.list``) → ``{name: {name, currentValue, defaultValue}}``."""
    out: dict[str, dict[str, str]] = {}
    templating = safe_object(db, "templating")
    if templating is None:
        return out
    for variable in safe_array(templating, "list") or []:
        if not isinstance(variable, dict):
            continue
        name = safe_string(variable, "name")
        if not name:
            continue
        info = {"name": name, "currentValue": _current_value(safe_object(variable, "current")),
                "defaultValue": ""}
        options = safe_array(variable, "options") or []
        if options and isinstance(options[0], dict):
            val = options[0].get("value")
            if isinstance(val, str):
                info["defaultValue"] = val
        if info["defaultValue"] == "" and safe_string(variable, "type") == "constant":
            info["defaultValue"] = safe_string(variable, "query")
        out[name] = info
    return out


def extract_dashboard_variables_v2(spec: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Переменные v2 (``variables[]``: ``{kind, spec}``)."""
    out: dict[str, dict[str, str]] = {}
    for vk in safe_array(spec, "variables") or []:
        if not isinstance(vk, dict):
            continue
        vspec = safe_object(vk, "spec")
        if vspec is None:
            continue
        name = safe_string(vspec, "name")
        if not name:
            continue
        info = {"name": name, "currentValue": _current_value(safe_object(vspec, "current")),
                "defaultValue": ""}
        options = safe_array(vspec, "options") or []
        if options and isinstance(options[0], dict):
            val = options[0].get("value")
            if isinstance(val, str):
                info["defaultValue"] = val
        kind = safe_string(vk, "kind")
        kind_stem = kind[:-len("Variable")] if kind.endswith("Variable") else kind
        if info["defaultValue"] == "" and kind_stem == "Constant":
            info["defaultValue"] = safe_string(vspec, "query")
        out[name] = info
    return out


def build_effective_variables(dashboard_vars: dict[str, dict[str, str]],
                              overrides: dict[str, str] | None) -> dict[str, str]:
    """Текущее значение, иначе значение по умолчанию, сверху — перекрытия."""
    effective: dict[str, str] = {}
    for name, info in dashboard_vars.items():
        if info.get("currentValue"):
            effective[name] = info["currentValue"]
        elif info.get("defaultValue"):
            effective[name] = info["defaultValue"]
    for name, value in (overrides or {}).items():
        effective[str(name)] = value if isinstance(value, str) else str(value)
    return effective


def _is_word_char(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch == "_")


def substitute_variables(query: str, variables: dict[str, str]) -> str:
    """Подстановка ``${v:opt}`` / ``$v`` / ``[[v]]`` (Go ``substituteVariables``)."""
    if not query:
        return query

    def _brace(match: "re.Match[str]") -> str:
        name = match.group(1)
        return variables.get(name, match.group(0))

    result = _RE_DOLLAR_BRACE.sub(_brace, query)

    for name, value in variables.items():
        prefix = "$" + name
        plen = len(prefix)
        buf: list[str] = []
        i = 0
        while i < len(result):
            if result[i] == "$" and result[i:i + plen] == prefix:
                after = i + plen
                if after == len(result) or not _is_word_char(result[after]):
                    buf.append(value)
                    i = after
                    continue
            buf.append(result[i])
            i += 1
        result = "".join(buf)

    return _RE_DOUBLE_BRACKET.sub(
        lambda m: variables.get(m.group(1), m.group(0)), result)


def find_variables_in_query(query: str, dashboard_vars: dict[str, dict[str, str]],
                            overrides: dict[str, str] | None) -> list[dict[str, str]]:
    """Переменные, упомянутые в тексте запроса (в порядке первого появления)."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for match in _RE_VAR_ANY.finditer(query or ""):
        name = match.group(1) or match.group(2) or match.group(3) or ""
        if not name or name in seen:
            continue
        seen.add(name)
        info = {"name": name, "currentValue": "", "defaultValue": ""}
        dash_var = dashboard_vars.get(name)
        if dash_var:
            info["defaultValue"] = dash_var.get("defaultValue", "")
            info["currentValue"] = dash_var.get("currentValue", "")
        override = (overrides or {}).get(name)
        if override is not None:
            info["currentValue"] = override
        out.append(info)
    return out


# --- панели и запросы (порт dashboard_helpers.go) ----------------------------


def find_panel_by_id(db: dict[str, Any], panel_id: int) -> dict[str, Any]:
    """Панель по ID, включая вложенные в row; тексты ошибок — Go-версии."""
    panels = safe_array(db, "panels")
    if panels is not None:
        for panel in panels:
            if not isinstance(panel, dict):
                continue
            if safe_int(panel, "id") == panel_id:
                return panel
            if safe_string(panel, "type") == "row":
                for nested in safe_array(panel, "panels") or []:
                    if isinstance(nested, dict) and safe_int(nested, "id") == panel_id:
                        return nested
        raise _util.ToolError(f"panel with ID {panel_id} not found")
    rows = safe_array(db, "rows")
    if rows is None:
        raise _util.ToolError("dashboard has no panels")
    for row in rows:
        if not isinstance(row, dict):
            continue
        for nested in safe_array(row, "panels") or []:
            if isinstance(nested, dict) and safe_int(nested, "id") == panel_id:
                return nested
    raise _util.ToolError(f"panel with ID {panel_id} not found")


def collect_all_panels(db: dict[str, Any]) -> list[dict[str, Any]]:
    """Все панели: ``panels`` (с вложенными в row) либо legacy ``rows[].panels``."""
    out: list[dict[str, Any]] = []
    panels = safe_array(db, "panels")
    if panels is not None:
        for panel in panels:
            if not isinstance(panel, dict):
                continue
            out.append(panel)
            if safe_string(panel, "type") == "row":
                out.extend(n for n in (safe_array(panel, "panels") or [])
                           if isinstance(n, dict))
        return out
    for row in safe_array(db, "rows") or []:
        if not isinstance(row, dict):
            continue
        out.extend(n for n in (safe_array(row, "panels") or []) if isinstance(n, dict))
    return out


def extract_query_expression(target: dict[str, Any]) -> str:
    """Выражение запроса из первого непустого поля (порядок полей — Go)."""
    for field in QUERY_FIELDS:
        val = safe_string(target, field)
        if val:
            return val
    return ""


def is_empty_target_value(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return val == ""
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


def target_describes_query(target: dict[str, Any]) -> bool:
    """Цель без строкового выражения всё же описывает запрос (Go ``targetDescribesQuery``)."""
    for field, val in target.items():
        if is_empty_target_value(val):
            continue
        if field in IDENTIFYING_FIELDS:
            return True
        if field not in STRUCTURED_FIELDS and field not in EDITOR_STATE_FIELDS:
            return True
    return False


def query_target_fields(target: dict[str, Any]) -> dict[str, Any]:
    """Поля цели для потребителя без ``datasource``/``refId`` (они в своих полях)."""
    return {k: v for k, v in target.items() if k not in ("datasource", "refId")}


def _variable_search_text(pq: dict[str, Any]) -> str:
    if pq["query"]:
        return pq["query"]
    return _json.dumps(pq["target"], ensure_ascii=False, sort_keys=True)


def extract_panel_queries(panel: dict[str, Any],
                          dashboard_vars: dict[str, dict[str, str]] | None,
                          overrides: dict[str, str] | None) -> list[dict[str, Any]]:
    """Запросы панели v1: цель → результат (datasource панели как значение по умолчанию)."""
    queries: list[dict[str, Any]] = []
    title = safe_string(panel, "title")
    targets = safe_array(panel, "targets")
    if targets is None:
        return queries
    panel_ds: dict[str, str] = {"uid": "", "type": ""}
    ds_field = safe_object(panel, "datasource")
    if ds_field is not None:
        panel_ds = {"uid": safe_string(ds_field, "uid"), "type": safe_string(ds_field, "type")}

    for item in targets:
        if not isinstance(item, dict):
            continue
        raw_query = extract_query_expression(item)
        ds_info = dict(panel_ds)
        target_ds = safe_object(item, "datasource")
        if target_ds is not None:
            if safe_string(target_ds, "uid"):
                ds_info["uid"] = safe_string(target_ds, "uid")
            if safe_string(target_ds, "type"):
                ds_info["type"] = safe_string(target_ds, "type")
        pq: dict[str, Any] = {
            "title": title,
            "query": raw_query,
            "datasource": ds_info,
            "refId": safe_string(item, "refId"),
        }
        if raw_query == "":
            if not target_describes_query(item):
                continue
            pq["target"] = query_target_fields(item)
        if dashboard_vars is not None:
            pq["requiredVariables"] = find_variables_in_query(
                _variable_search_text(pq), dashboard_vars, overrides)
            effective = build_effective_variables(dashboard_vars, overrides)
            pq["processedQuery"] = substitute_variables(raw_query, effective)
            ds_info["uid"] = substitute_variables(ds_info["uid"], effective)
            pq["datasource"] = ds_info
        queries.append(pq)
    return queries


# --- схема v2 (порт dashboard_v2.go) ----------------------------------------


def collect_elements_v2(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Элементы v2 (``elements``), сортировка по id, затем по имени."""
    elements = safe_object(spec, "elements")
    if elements is None:
        return []
    out: list[dict[str, Any]] = []
    for name, raw in elements.items():
        if not isinstance(raw, dict):
            continue
        inner = safe_object(raw, "spec")
        if inner is None:
            continue
        out.append({"name": name, "kind": safe_string(raw, "kind"), "spec": inner})
    out.sort(key=lambda el: (safe_int(el["spec"], "id"), el["name"]))
    return out


def collect_all_panels_v2(spec: dict[str, Any]) -> list[dict[str, Any]]:
    return [el["spec"] for el in collect_elements_v2(spec) if el["kind"] == "Panel"]


def has_panels_source(db: dict[str, Any]) -> bool:
    """Есть ли у тела дашборда источник панелей (``panels`` или legacy ``rows``).

    Нужно, чтобы отличить «панелей нет» от «панели в схеме v2»: legacy REST
    ``/api/dashboards/uid/<uid>`` в Go всегда уходит в путь v1 (``isV2=false``),
    и v2-тело он бы отдал пустым списком. Порт различает случаи по форме тела.
    """
    return safe_array(db, "panels") is not None or safe_array(db, "rows") is not None


def find_panel_by_id_v2(spec: dict[str, Any], panel_id: int) -> dict[str, Any]:
    for el in collect_elements_v2(spec):
        if el["kind"] == "Panel" and safe_int(el["spec"], "id") == panel_id:
            return el["spec"]
    raise _util.ToolError(f"panel with ID {panel_id} not found")


def extract_panel_queries_v2(panel: dict[str, Any],
                             dashboard_vars: dict[str, dict[str, str]] | None,
                             overrides: dict[str, str] | None) -> list[dict[str, Any]]:
    """Запросы панели v2: ``data.spec.queries[].spec.query`` (group/name/spec)."""
    queries: list[dict[str, Any]] = []
    title = safe_string(panel, "title")
    data = safe_object(panel, "data")
    if data is None:
        return queries
    data_spec = safe_object(data, "spec")
    if data_spec is None:
        return queries
    for item in safe_array(data_spec, "queries") or []:
        if not isinstance(item, dict):
            continue
        pq_spec = safe_object(item, "spec")
        if pq_spec is None:
            continue
        query = safe_object(pq_spec, "query")
        if query is None:
            continue
        ds_info = {"uid": "", "type": safe_string(query, "group")}
        ds_ref = safe_object(query, "datasource")
        if ds_ref is not None:
            ds_info["uid"] = safe_string(ds_ref, "name")
        body = safe_object(query, "spec")
        raw_query = extract_query_expression(body) if body is not None else ""
        result: dict[str, Any] = {
            "title": title,
            "query": raw_query,
            "datasource": ds_info,
            "refId": safe_string(pq_spec, "refId"),
        }
        if raw_query == "":
            if body is None or not target_describes_query(body):
                continue
            result["target"] = query_target_fields(body)
        if dashboard_vars is not None:
            result["requiredVariables"] = find_variables_in_query(
                _variable_search_text(result), dashboard_vars, overrides)
            effective = build_effective_variables(dashboard_vars, overrides)
            result["processedQuery"] = substitute_variables(raw_query, effective)
            ds_info["uid"] = substitute_variables(ds_info["uid"], effective)
            result["datasource"] = ds_info
        queries.append(result)
    return queries


# --- сводка (порт getDashboardSummary/dashboardSummaryV2) -------------------


def extract_panel_summary(panel: dict[str, Any]) -> dict[str, Any]:
    targets = safe_array(panel, "targets")
    return {
        "id": safe_int(panel, "id"),
        "title": safe_string(panel, "title"),
        "type": safe_string(panel, "type"),
        "description": safe_string(panel, "description"),
        "queryCount": len(targets) if targets is not None else 0,
    }


def extract_variable_summary(variable: dict[str, Any]) -> dict[str, Any]:
    return {"name": safe_string(variable, "name"),
            "type": safe_string(variable, "type"),
            "label": safe_string(variable, "label")}


def _drop_empty(payload: dict[str, Any]) -> dict[str, Any]:
    """Поля ``omitempty`` Go: пустая строка/список/None в вывод не попадают."""
    return {k: v for k, v in payload.items() if v not in ("", None, [])}


def dashboard_summary(uid: str, res: dict[str, Any]) -> dict[str, Any]:
    spec = res["spec"]
    meta = res["meta"]
    if res["isV2"]:
        summary: dict[str, Any] = {
            "uid": uid,
            "title": safe_string(spec, "title"),
            "description": safe_string(spec, "description"),
            "tags": safe_string_slice(spec, "tags"),
            "panelCount": 0,
            "panels": [],
            "timeRange": {"from": "", "to": ""},
        }
        ts = safe_object(spec, "timeSettings")
        if ts is not None:
            summary["timeRange"] = {"from": safe_string(ts, "from"),
                                    "to": safe_string(ts, "to")}
            summary["refresh"] = safe_string(ts, "autoRefresh")
        for el in collect_elements_v2(spec):
            item = {"id": safe_int(el["spec"], "id"),
                    "title": safe_string(el["spec"], "title"),
                    "type": "", "description": safe_string(el["spec"], "description"),
                    "queryCount": 0}
            if el["kind"] == "Panel":
                viz = safe_object(el["spec"], "vizConfig")
                if viz is not None:
                    item["type"] = safe_string(viz, "group")
                data = safe_object(el["spec"], "data")
                if data is not None:
                    data_spec = safe_object(data, "spec")
                    if data_spec is not None:
                        item["queryCount"] = len(safe_array(data_spec, "queries") or [])
            else:
                item["type"] = el["kind"]
            summary["panels"].append(item)
        summary["panelCount"] = len(summary["panels"])
        variables = []
        for vk in safe_array(spec, "variables") or []:
            if not isinstance(vk, dict):
                continue
            kind = safe_string(vk, "kind")
            kind_stem = kind[:-len("Variable")] if kind.endswith("Variable") else kind
            item = {"name": "", "type": kind_stem.lower(), "label": ""}
            vspec = safe_object(vk, "spec")
            if vspec is not None:
                item["name"] = safe_string(vspec, "name")
                item["label"] = safe_string(vspec, "label")
            variables.append(item)
        summary["variables"] = variables
        if meta is not None:
            summary["meta"] = meta
        return _drop_empty(summary)

    summary = {
        "uid": uid,
        "title": safe_string(spec, "title"),
        "description": safe_string(spec, "description"),
        "tags": safe_string_slice(spec, "tags"),
        "panelCount": 0,
        "panels": [],
        "timeRange": {"from": "", "to": ""},
        "refresh": safe_string(spec, "refresh"),
    }
    time_obj = safe_object(spec, "time")
    if time_obj is not None:
        summary["timeRange"] = {"from": safe_string(time_obj, "from"),
                                "to": safe_string(time_obj, "to")}
    panels = safe_array(spec, "panels")
    if panels is not None:
        summary["panelCount"] = len(panels)
        summary["panels"] = [extract_panel_summary(p) for p in panels if isinstance(p, dict)]
    else:
        rows = safe_array(spec, "rows")
        if rows is not None:
            for row in rows:
                if not isinstance(row, dict):
                    continue
                for nested in safe_array(row, "panels") or []:
                    if isinstance(nested, dict):
                        summary["panels"].append(extract_panel_summary(nested))
            summary["panelCount"] = len(summary["panels"])
    templating = safe_object(spec, "templating")
    if templating is not None:
        variables = [extract_variable_summary(v)
                     for v in (safe_array(templating, "list") or []) if isinstance(v, dict)]
        summary["variables"] = variables
    if meta is not None:
        summary["meta"] = meta
    return _drop_empty(summary)


# --- JSONPath (подмножество gval/jsonpath: $.a.b[0].c[*].d) ------------------


class _JSONPathError(Exception):
    """Ошибка разбора/применения JSONPath (текст уходит в Go-формат сообщения)."""


_SEGMENT_RE = re.compile(r"\.([^.\[\]]+)|\[(\*|\d+|'[^']*'|\"[^\"]*\")\]")


def parse_jsonpath(path: str) -> list[tuple[str, Any]]:
    """Разобрать ``$``-путь в сегменты: ``('key', name)`` / ``('index', n)`` / ``('wild', None)``."""
    text = (path or "").strip()
    if not text.startswith("$"):
        raise _JSONPathError("JSONPath expression must start with '$'")
    segments: list[tuple[str, Any]] = []
    pos = 1
    while pos < len(text):
        match = _SEGMENT_RE.match(text, pos)
        if not match:
            raise _JSONPathError(f"unexpected token at position {pos}")
        pos = match.end()
        if match.group(1) is not None:
            segments.append(("key", match.group(1)))
            continue
        token = match.group(2)
        if token == "*":
            segments.append(("wild", None))
        elif token.isdigit():
            segments.append(("index", int(token)))
        else:
            segments.append(("key", token[1:-1]))
    return segments


def _walk(data: Any, segments: list[tuple[str, Any]]) -> list[Any]:
    nodes = [data]
    for kind, arg in segments:
        nxt: list[Any] = []
        for node in nodes:
            if kind == "key":
                if isinstance(node, dict) and arg in node:
                    nxt.append(node[arg])
            elif kind == "index":
                if isinstance(node, list) and -len(node) <= arg < len(node):
                    nxt.append(node[arg])
            else:  # wild
                if isinstance(node, list):
                    nxt.extend(node)
                elif isinstance(node, dict):
                    nxt.extend(node.values())
        nodes = nxt
        if not nodes:
            return []
    return nodes


def evaluate_jsonpath(data: Any, path: str) -> Any:
    """Результат JSONPath: одно значение или список (как ``jsonpath.Get``)."""
    segments = parse_jsonpath(path)
    nodes = _walk(data, segments)
    multi = any(kind in ("wild", "index") for kind, _ in segments)
    if multi:
        return nodes
    if not nodes:
        return _MISSING
    return nodes[0]


class _Missing:
    """Отсутствующее значение (порт ошибки jsonpath «unknown key»)."""

    def __repr__(self) -> str:  # pragma: no cover - отладочный вид
        return "<missing>"


_MISSING = _Missing()


# --- обработчики (ключ — Go-обработчик) --------------------------------------


def get_dashboard_by_uid_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getDashboardByUID``: ``GET /api/dashboards/uid/<uid>`` (или снимок версии)."""
    uid = str(args.get("uid") or "")
    version = args.get("version")
    if version is not None:
        try:
            version = int(version)
        except (TypeError, ValueError):
            raise _util.ToolError("version must be a positive integer") from None
    res = fetch_dashboard(uid, ctx, args, version)
    payload: dict[str, Any] = {"dashboard": res["spec"], "isV2": res["isV2"]}
    if res["meta"] is not None:
        payload["meta"] = res["meta"]
    if res["apiVersion"]:
        payload["apiVersion"] = res["apiVersion"]
    return _util.ok(payload, args).to_mcp()


def get_dashboard_panel_queries_handler(args: dict[str, Any],
                                        ctx: ToolContext) -> dict[str, Any]:
    """``GetDashboardPanelQueriesTool``: запросы панелей (v1 и v2), с подстановкой переменных."""
    try:
        res = fetch_dashboard(str(args.get("uid") or ""), ctx, args)
    except _util.ToolError as exc:
        raise _util.ToolError(f"get dashboard by uid: {exc}") from exc
    db = res["spec"]
    if db is None:
        raise _util.ToolError("dashboard is not a JSON object")
    # Go: переменные дашборда извлекаются, только когда аргумент задан
    # (``args.Variables != nil``), даже если это пустой объект
    has_overrides = args.get("variables") is not None
    overrides = args.get("variables") if isinstance(args.get("variables"), dict) else {}
    panel_id = args.get("panelId")
    # Схема v2 выбирается по форме ТЕЛА, а не по флагу legacy-эндпоинта: Go-путь
    # v1 на v2-теле вернул бы пустой список запросов молча (класс «тихий
    # зелёный»), а вызывающему нужны его запросы. Формы v1 (``panels`` /
    # legacy ``rows``) идут прежним путём без изменений.
    if res["isV2"] or not has_panels_source(db):
        dash_vars = extract_dashboard_variables_v2(db) if has_overrides else None
        if panel_id is not None:
            panels = [find_panel_by_id_v2(db, int(panel_id))]
        else:
            panels = collect_all_panels_v2(db)
        result: list[dict[str, Any]] = []
        for panel in panels:
            result.extend(extract_panel_queries_v2(panel, dash_vars, overrides))
        return _util.ok(result, args).to_mcp()

    dash_vars = extract_dashboard_variables(db) if has_overrides else None
    if panel_id is not None:
        panels = [find_panel_by_id(db, int(panel_id))]
    else:
        panels = collect_all_panels(db)
    result = []
    for panel in panels:
        result.extend(extract_panel_queries(panel, dash_vars, overrides))
    return _util.ok(result, args).to_mcp()


def get_dashboard_property_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getDashboardProperty``: JSONPath по нативной схеме дашборда."""
    json_path = str(args.get("jsonPath") or "")
    try:
        res = fetch_dashboard(str(args.get("uid") or ""), ctx, args)
    except _util.ToolError as exc:
        raise _util.ToolError(f"get dashboard by uid: {exc}") from exc
    try:
        value = evaluate_jsonpath(res["spec"], json_path)
    except _JSONPathError as exc:
        raise _util.ToolError(f"create JSONPath evaluable '{json_path}': {exc}") from exc
    if value is _MISSING:
        raise _util.ToolError(f"apply JSONPath '{json_path}': unknown key")
    return _util.ok(value, args).to_mcp()


def get_dashboard_summary_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getDashboardSummary``: компактная сводка без полного JSON."""
    uid = str(args.get("uid") or "")
    try:
        res = fetch_dashboard(uid, ctx, args)
    except _util.ToolError as exc:
        raise _util.ToolError(f"get dashboard by uid: {exc}") from exc
    if res["spec"] is None:
        raise _util.ToolError("dashboard is not a JSON object")
    return _util.ok(dashboard_summary(uid, res), args).to_mcp()


# --- запись дашборда (tools/dashboard.go:905, логика :400-620) --------------

PATCH_OPS = ("add", "remove", "replace")


def _json_pointer_tokens(path: str) -> list[Any]:
    """JSONPath патча → токены для применения (фильтры и wildcard запрещены)."""
    if not isinstance(path, str) or not path.startswith("$"):
        raise _util.ToolError(f"JSONPath expression must start with '$': {path!r}")
    if "[?(" in path:
        raise _util.ToolError(
            f"JSONPath filters are not supported in patch operations: {path}")
    if "[*]" in path:
        raise _util.ToolError(
            f"wildcard '[*]' is not supported in patch operations: {path}")
    if path.strip() == "$":
        raise _util.ToolError("JSONPath expression must not be empty")
    tokens: list[Any] = []
    for index, (kind, value) in enumerate(parse_jsonpath(path)):
        if kind == "key":
            tokens.append(value)
        elif kind == "index":
            tokens.append(int(value))
        elif kind == "wildcard":
            raise _util.ToolError(
                f"wildcard is not supported in patch operations: {path}")
        else:
            raise _util.ToolError(f"at segment {index} ({value}): unsupported JSONPath segment")
    return tokens


def apply_patch_operations(document: dict[str, Any], operations: list[Any]) -> dict[str, Any]:
    """Порт ApplicationPatch: ``add``/``remove``/``replace`` по JSONPath документа."""
    import copy

    result = copy.deepcopy(document)
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise _util.ToolError(f"operation {index}: operation must be an object")
        op = str(operation.get("op") or "").strip()
        path = str(operation.get("path") or "")
        if op not in PATCH_OPS:
            raise _util.ToolError(f"operation {index}: unsupported operation '{op}'")
        try:
            tokens = _json_pointer_tokens(path)
        except _util.ToolError as exc:
            raise _util.ToolError(f"operation {index} ({op} at {path}): {exc}") from exc
        if not tokens:
            raise _util.ToolError(
                f"operation {index} ({op} at {path}): cannot patch the document root")
        container: Any = result
        for token in tokens[:-1]:
            try:
                container = container[token]
            except (KeyError, IndexError, TypeError):
                raise _util.ToolError(
                    f"operation {index} ({op} at {path}): path not found") from None
        last = tokens[-1]
        try:
            if op == "add":
                value = operation.get("value")
                if isinstance(container, list):
                    container.append(value)
                else:
                    container[last] = value
            elif op == "remove":
                if isinstance(container, list):
                    del container[int(last)]
                else:
                    del container[last]
            else:  # replace
                if isinstance(container, dict) and last not in container:
                    raise KeyError(last)
                container[last] = operation.get("value")
        except (KeyError, IndexError, TypeError, ValueError):
            raise _util.ToolError(
                f"operation {index} ({op} at {path}): path not found") from None
    return result


def update_dashboard_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``updateDashboard`` — единственный write домена (SDD dashboard §3.2).

    Ровно один из двух режимов: патч (``uid`` + ``operations``) или полная
    замена (``dashboard``). Патч читает текущий дашборд, применяет операции и
    пишет результат через ``POST /api/dashboards/db``.
    """
    uid = str(args.get("uid") or "").strip()
    operations = args.get("operations")
    dashboard = args.get("dashboard")
    has_ops = isinstance(operations, list) and bool(operations)
    if uid and not has_ops and dashboard is None:
        raise _util.ToolError(
            "'uid' was provided without 'operations'. To patch an existing dashboard, "
            "provide 'operations'; to replace it, provide 'dashboard'.")
    if has_ops and not uid:
        raise _util.ToolError(
            "'operations' were provided without 'uid'. Patch operations need the dashboard uid.")
    if not has_ops and dashboard is None:
        raise _util.ToolError(
            "no dashboard content provided. You must use one of two modes: patch an "
            "existing dashboard with 'uid' and 'operations', or replace one with "
            "'dashboard'. Do NOT retry this same call — choose a mode.")
    if has_ops:
        try:
            current = fetch_dashboard(uid, ctx, args)
        except _util.ToolError as exc:
            raise _util.ToolError(f"get dashboard by uid: {exc}") from exc
        if not isinstance(current["spec"], dict):
            raise _util.ToolError("dashboard is not a JSON object")
        document = apply_patch_operations(current["spec"], operations)
    else:
        if not isinstance(dashboard, dict):
            raise _util.ToolError("dashboard must be a JSON object")
        document = dict(dashboard)
    body: dict[str, Any] = {
        "dashboard": document,
        "overwrite": bool(args.get("overwrite")),
    }
    if args.get("folderUid") not in (None, ""):
        body["folderUid"] = args["folderUid"]
    if args.get("message") not in (None, ""):
        body["message"] = args["message"]
    if args.get("userId") not in (None, ""):
        body["userId"] = args["userId"]
    resp = _util.grafana_request(ctx, "POST", "/api/dashboards/db", json_payload=body,
                                 args=args, what="update dashboard")
    return _util.ok(_util.json_body(resp), args).to_mcp()


# --- список версий (tools/dashboard_versions.go, регистратор AddDashboardTools) --

#: поля компактной записи версии (Go DashboardVersionSummary; все кроме version — omitempty)
VERSION_FIELDS = ("version", "createdBy", "created", "message")


def format_version_time(value: Any) -> str:
    """Порт formatDashboardVersionTime: UTC RFC3339, нулевое время — пустая строка."""
    if value in (None, ""):
        return ""
    text = str(value).strip()
    if not text:
        return ""
    # "0001-01-01T00:00:00Z" — нулевое время Go (t.IsZero())
    if text.startswith("0001-01-01"):
        return ""
    try:
        from datetime import datetime, timezone

        normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
        moment = datetime.fromisoformat(normalized)
    except ValueError:
        return text
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def decode_version_list(raw: str) -> list[dict[str, Any]]:
    """Порт decodeDashboardVersionList: {versions:[…]} либо голый массив (Grafana 11)."""
    body = (raw or "").strip()
    if not body:
        raise _util.ToolError("decode dashboard versions: empty response")
    try:
        parsed = _json.loads(body)
    except ValueError as exc:
        raise _util.ToolError(f"decode dashboard versions: {exc}") from exc
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        versions = parsed.get("versions")
        if versions is None:
            return []
        if not isinstance(versions, list):
            raise _util.ToolError(
                "decode dashboard versions: unexpected dashboard versions payload")
        return [item for item in versions if isinstance(item, dict)]
    raise _util.ToolError(
        "decode dashboard versions: unexpected dashboard versions payload")


def summarize_versions(versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Порт listDashboardVersions: компактные записи, version присутствует всегда."""
    out: list[dict[str, Any]] = []
    for item in versions:
        try:
            number = int(item.get("version") or 0)
        except (TypeError, ValueError):
            number = 0
        record: dict[str, Any] = {"version": number}
        for key in VERSION_FIELDS[1:]:
            if key == "created":
                value = format_version_time(item.get(key))
            else:
                value = str(item.get(key) or "")
            if value:
                record[key] = value
        out.append(record)
    return out


def list_dashboard_versions_handler(args: dict[str, Any],
                                    ctx: ToolContext) -> dict[str, Any]:
    """listDashboardVersions: GET версий дашборда, оба формата тела Grafana 11/12."""
    uid = str(args.get("uid") or "")
    if not uid:
        raise _util.ToolError("uid is required")
    params: list[tuple[str, Any]] = []
    for key in ("limit", "start"):
        value = args.get(key)
        if value is None or value == "":
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0:  # Go: params.SetLimit/SetStart только при > 0
            params.append((key, str(number)))
    resp = _util.grafana_request(ctx, "GET",
                                 f"/api/dashboards/uid/{_util.path_escape(uid)}/versions",
                                 params=params or None, args=args,
                                 what="list dashboard versions for " + _go_quote(uid))
    raw = resp.body.decode("utf-8", errors="replace")
    return _util.ok(summarize_versions(decode_version_list(raw)), args).to_mcp()


def _go_quote(text: str) -> str:
    """%q Go для подстановки в текст ошибки."""
    escaped = text.replace(chr(92), chr(92) * 2).replace('"', chr(92) + '"')
    return '"' + escaped + '"'


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "getDashboardByUID": get_dashboard_by_uid_handler,
    "listDashboardVersions": list_dashboard_versions_handler,
    "GetDashboardPanelQueriesTool": get_dashboard_panel_queries_handler,
    "getDashboardProperty": get_dashboard_property_handler,
    "getDashboardSummary": get_dashboard_summary_handler,
    "updateDashboard": update_dashboard_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику).

    Заглушку ``update_dashboard`` ставит обёртка ``_util.register_impls``
    (канон ``dmo``/``plain``); в ``ro`` write-инструмента нет вовсе.
    """
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
