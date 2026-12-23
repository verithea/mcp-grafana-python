"""Домен SDD ``alerting`` (6 инструментов) — порт Go ``tools/alerting*.go`` (З-3б).

Домен = ``AddAlertingTools`` (2 инструмента) + блок ``(нет)`` из ``domain_map.csv``
(``alerting_manage_routing``, ``alerting_routing_write``, ``alerting_silences_read``,
``alerting_silences_write``): 2 read / 4 write, 29 полей в схеме домена.

Карта Go-источников (тег ``v2.0.2``, ``_Скрипты_и_логи/_vendor/mcp-grafana/tools``):
    * ``alerting_manage_rules_handlers.go`` — ``manageRulesRead`` /
      ``manageRulesReadWrite``: ``list|get|versions`` (+ ``create|update|delete``
      у write-варианта), сводки правил, подробность правила;
    * ``alerting_manage_rules_types.go`` — параметры, ``buildGetRulesOpts``,
      валидация состояний/фильтров;
    * ``alerting_client.go`` — ``GetRules`` (``/api/prometheus/grafana/api/v1/rules``)
      и ``GetRuleVersions`` (``/api/ruler/grafana/api/v1/rule/<uid>/versions``);
    * ``alerting_routing.go`` — ``manageRouting`` (5 get-операций) и
      ``manageRoutingWrite`` (``create_contact_point``);
    * ``alerting_contact_points.go`` — ``createContactPoint`` / ``listContactPoints``;
    * ``alerting_silences.go`` — ``manageSilencesRead`` / ``manageSilencesReadWrite``
      (Alertmanager v2 через ``/api/alertmanager/grafana/api/v2``).

Имена инструментов в коде не перечисляются (S-9): привязка — по имени Go-обработчика
(``HANDLERS``), состав — из ``mcpg_spec``.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable
from urllib.parse import quote

from ..core.context import ToolContext
from ..core.errors import McpgError
from . import _util
from ._util import ToolError

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module("mcpg.core.config")

DOMAIN_GO = "AddAlertingTools"
#: имя модуля для ``registry.contracts_of_module`` — ровно тем же правилом, что
#: ``Contract.module`` (домен ``AddAlertingTools`` → ``alerting``; блок ``(нет)`` →
#: ``unassigned``): домен alerting включает 4 инструмента вне Go-домена, и без
#: ``unassigned`` привязка по обработчику до них не доходит. Контракты других
#: «свободных» инструментов привязку не находят и остаются заглушками (S-4c).
MODULES_WITH_FREE = ("alerting", "unassigned")
MODULE = "alerting"
#: домен-«носитель»: заглушки на чужих контрактах (``unassigned``) — не признак
#: недоделанности ЭТОГО домена, а роль чужого модуля (см. S-4c); S-4c читает этот флаг
DOMAIN_ROLE = "impl"
TOOL_COUNT = 6

# --- константы Go (дословно) -------------------------------------------------

RULES_PATH = "/api/prometheus/grafana/api/v1/rules"
VERSIONS_PATH = "/api/ruler/grafana/api/v1/rule/{uid}/versions"
RULE_PATH = "/api/v1/provisioning/alert-rules"
POLICY_TREE_PATH = "/api/v1/provisioning/policies"
CONTACT_POINTS_PATH = "/api/v1/provisioning/contact-points"
MUTE_TIMINGS_PATH = "/api/v1/provisioning/mute-timings"
SILENCES_BASE = "/api/alertmanager/grafana/api/v2"

MAX_RULES_LIMIT = 200
MAX_ALERTS_LIMIT = 200
DEFAULT_RULES_LIMIT = 200
DEFAULT_LIST_CONTACT_POINTS_LIMIT = 100
DEFAULT_SILENCE_CREATED_BY = "grafana-assistant"
RULE_UID_LABEL = "__alert_rule_uid__"
RULE_NAMESPACE_UID_LABEL = "__alert_rule_namespace_uid__"

VALID_ALERT_STATES = frozenset({"firing", "pending", "normal", "recovering",
                                "nodata", "error"})
CONTACT_POINT_UID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,40}$")

#: префикс сообщений — имя MCP-инструмента берётся из контракта SDD (S-9: без литералов)
_TOOL_LABELS: dict[str, str] = {}


def _label(handler: str, args: dict[str, Any] | None = None) -> str:
    """Имя инструмента для текста ошибки: контракт текущего вызова или карта модуля."""
    name = ""
    try:
        contract = _util.contract_of(args or {})
        if contract is not None and (contract.go_handler or "") == handler:
            name = contract.name
    except Exception:  # noqa: BLE001 — карта модуля ниже покрывает этот случай
        name = ""
    if not name:
        if handler not in _TOOL_LABELS:
            from .registry import default_registry

            for tool in default_registry().all():
                key = (tool.contract.go_handler or "").strip()
                if key:
                    _TOOL_LABELS[key] = tool.contract.name
        name = _TOOL_LABELS.get(handler, handler)
    return name


def _err(handler: str, message: str, args: dict[str, Any] | None = None) -> ToolError:
    """Ошибка в тексте Go: ``<инструмент>: <причина>`` (имя — из контракта SDD)."""
    return ToolError(f"{_label(handler, args)}: {message}")


# --- селекторы Prometheus (порт prometheus labels + parseSelectorStrings) -----

_LABEL_NAME_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_OPERATORS = ("=~", "!~", "!=", "=")


def _unquote(text: str) -> str:
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ValueError(f"invalid quoted value {text!r}: {exc}") from exc
    return text


def parse_selector(text: str) -> list[tuple[str, str, str]]:
    """Разобрать ``{a="1", b=~"x.*"}`` в список ``(имя, оператор, значение)``."""
    body = (text or "").strip()
    if not body.startswith("{") or not body.endswith("}"):
        raise ValueError(
            f"invalid label selector {text!r}: must be enclosed in braces, "
            'e.g. \'{severity="critical"}\'')
    body = body[1:-1].strip()
    out: list[tuple[str, str, str]] = []
    for part in body.split(",") if body else []:
        item = part.strip()
        if not item:
            continue
        name, op, value = item, "=", ""
        for candidate in _OPERATORS:
            idx = item.find(candidate)
            if idx > 0:
                name = item[:idx].strip()
                value = _unquote(item[idx + len(candidate):].strip())
                op = candidate
                break
        if not _LABEL_NAME_RE.fullmatch(name):
            raise ValueError(f"invalid label selector {text!r}: bad label name {name!r}")
        out.append((name, op, value))
    return out


def parse_matcher(text: str) -> tuple[str, str, str]:
    """Разобрать ``severity="critical"`` — матчер инстансов правил."""
    for op in _OPERATORS:
        idx = text.find(op)
        if idx > 0:
            name = text[:idx].strip()
            if not _LABEL_NAME_RE.fullmatch(name):
                raise ValueError(f"invalid matcher {text!r}: bad label name {name!r}")
            return name, op, _unquote(text[idx + len(op):].strip())
    raise ValueError(f"invalid matcher {text!r}: expected <label><op><value>")


def _matcher_holds(operator: str, expected: str, actual: str) -> bool:
    if operator == "=":
        return actual == expected
    if operator == "!=":
        return actual != expected
    try:
        hit = re.fullmatch(expected, actual) is not None
    except re.error as exc:
        raise ValueError(f"invalid regex {expected!r}: {exc}") from exc
    return hit if operator == "=~" else not hit


def _selectors_match(labels: dict[str, str], selectors: list[tuple[str, str, str]]) -> bool:
    return all(_matcher_holds(op, value, str(labels.get(name, "")))
               for name, op, value in selectors)


# --- общие помощники домена --------------------------------------------------


def _str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    return "" if value is None else str(value)


def _int(args: dict[str, Any], key: str, default: int = 0) -> int:
    value = args.get(key)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"{key} must be an integer, got {value!r}") from exc


def _bool(args: dict[str, Any], key: str, default: bool) -> bool:
    value = args.get(key)
    return default if value is None else bool(value)


def _dict_or_raise(data: Any, what: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ToolError(f"{what}: ожидался JSON-объект")
    return data


def _list_or_raise(data: Any, what: str) -> list[Any]:
    if not isinstance(data, list):
        raise ToolError(f"{what}: ожидался JSON-массив")
    return data


# --- alerting_rules_read / alerting_rules_write: list/get/versions -------------


def build_get_rules_opts(args: dict[str, Any], folder_uid: str,
                         rule_group: str) -> dict[str, Any]:
    """Порт ``buildGetRulesOpts``: валидация фильтров + опции запроса."""
    rule_limit = _int(args, "rule_limit")
    if rule_limit < 0:
        raise ToolError(f"invalid rule_limit: {rule_limit}, must be >= 0")
    search_folder = _str(args, "search_folder")
    if folder_uid and search_folder:
        raise ToolError("folder_uid and search_folder are mutually exclusive")
    states = [str(s) for s in (args.get("states") or [])]
    for state in states:
        if state not in VALID_ALERT_STATES:
            raise ToolError(
                f'invalid state "{state}", must be one of: firing, pending, normal, '
                "recovering, nodata, error")
    matchers = [str(m) for m in (args.get("matchers") or [])]
    for text in matchers:
        try:
            parse_matcher(text)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
    return {
        "folder_uid": folder_uid,
        "search.folder": search_folder,
        "rule_group": rule_group,
        "search.rule_name": _str(args, "search_rule_name"),
        "rule_type": _str(args, "rule_type"),
        "states": states,
        "rule_limit": min(rule_limit, MAX_RULES_LIMIT),
        "limit_alerts": min(_int(args, "limit_alerts"), MAX_ALERTS_LIMIT),
        "matchers": matchers,
    }


def query_params(opts: dict[str, Any], *, include_internal_labels: bool
                 ) -> list[tuple[str, str]]:
    """Порт ``GetRulesOpts.queryValues`` (порядок ключей Go сохранён)."""
    params: list[tuple[str, str]] = []
    for key in ("folder_uid", "search.folder", "rule_group", "search.rule_name", "rule_type"):
        if opts.get(key):
            params.append((key, str(opts[key])))
    for state in opts.get("states") or []:
        params.append(("state", state))
    if opts.get("rule_limit"):
        params.append(("rule_limit", str(opts["rule_limit"])))
    if opts.get("limit_alerts"):
        params.append(("limit_alerts", str(opts["limit_alerts"])))
    if include_internal_labels:
        params.append(("includeInternalLabels", "true"))
    for text in opts.get("matchers") or []:
        name, op, value = parse_matcher(text)
        params.append(("matcher", json.dumps(
            {"name": name, "value": value, "isRegex": op in ("=~", "!~"),
             "isEqual": op in ("=", "=~")}, separators=(",", ":"))))
    return params


def _public_rule_labels(labels: dict[str, Any]) -> dict[str, str]:
    return {k: str(v) for k, v in (labels or {}).items()
            if not k.startswith("__") and not k.startswith("grafana_alert")}


def _duration_text(seconds: Any) -> str:
    """Длительность Go ``time.Duration`` в секундах → текст (``300`` → ``5m``)."""
    try:
        value = float(seconds or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return "0s"
    if value % 3600 == 0:
        return f"{int(value / 3600)}h"
    if value % 60 == 0:
        return f"{int(value / 60)}m"
    return f"{value:g}s"


def convert_rules_response_to_summary(resp: dict[str, Any]) -> list[dict[str, Any]]:
    """Порт ``convertRulesResponseToSummary``: группы → плоский список сводок."""
    out: list[dict[str, Any]] = []
    data = resp.get("data") or {}
    for group in data.get("groups") or []:
        if not isinstance(group, dict):
            continue
        for rule in group.get("rules") or []:
            if not isinstance(rule, dict):
                continue
            labels = _public_rule_labels(rule.get("labels") or {})
            uid = rule.get("uid") or (rule.get("labels") or {}).get(RULE_UID_LABEL, "")
            folder_uid = (group.get("folderUid") or rule.get("folderUid")
                          or (rule.get("labels") or {}).get(RULE_NAMESPACE_UID_LABEL, ""))
            row: dict[str, Any] = {"uid": uid, "title": rule.get("name") or ""}
            candidates = (("type", rule.get("type")), ("state", rule.get("state")),
                          ("health", rule.get("health")), ("folder_uid", folder_uid),
                          ("rule_group", group.get("name")),
                          ("for", _duration_text(rule.get("duration"))),
                          ("last_evaluation", rule.get("lastEvaluation")),
                          ("labels", labels or None),
                          ("annotations", dict(rule.get("annotations") or {}) or None),
                          ("query", rule.get("query")))
            for key, value in candidates:
                if value:
                    row[key] = value
            out.append(row)
    return out


def _apply_rule_limit(summaries: list[dict[str, Any]], rule_limit: int) -> list[dict[str, Any]]:
    limit = min(rule_limit or DEFAULT_RULES_LIMIT, MAX_RULES_LIMIT)
    return summaries[:limit]


def _filter_summaries(summaries: list[dict[str, Any]], selectors: list[tuple[str, str, str]],
                      rule_type: str) -> list[dict[str, Any]]:
    out = summaries
    if selectors:
        out = [s for s in out if _selectors_match(s.get("labels") or {}, selectors)]
    if rule_type:
        out = [s for s in out if s.get("type") == rule_type]
    return out


def list_grafana_rules(ctx: ToolContext, args: dict[str, Any], opts: dict[str, Any],
                       selectors: list[tuple[str, str, str]]) -> Any:
    """Порт ``listGrafanaRules``: сводки правил Grafana + клиентские фильтры."""
    resp = _util.grafana_request(ctx, "GET", RULES_PATH,
                                 params=query_params(opts, include_internal_labels=True),
                                 args=args, what="listing alert rules")
    summaries = convert_rules_response_to_summary(_dict_or_raise(_json(resp),
                                                                 "listing alert rules"))
    summaries = _filter_summaries(summaries, selectors, _str(args, "rule_type"))
    summaries = _apply_rule_limit(summaries, _int(args, "rule_limit"))
    return _util.list_result("rules", summaries, args).to_mcp()


def _json(resp: Any) -> Any:
    return _util.json_body(resp)


def get_rule_versions(ctx: ToolContext, args: dict[str, Any], rule_uid: str) -> Any:
    """Порт ``GetRuleVersions``: история версий правила."""
    if not rule_uid:
        raise ToolError("rule_uid is required for 'versions' operation")
    resp = _util.grafana_request(ctx, "GET", VERSIONS_PATH.format(uid=quote(rule_uid, safe="")),
                                 args=args, what="get rule versions")
    return _util.list_result("versions", _list_or_raise(_json(resp), "get rule versions"),
                             args).to_mcp()


def get_alert_rule_detail(ctx: ToolContext, args: dict[str, Any], rule_uid: str,
                          limit_alerts: int) -> Any:
    """Порт ``getAlertRuleDetail``: конфигурация правила + runtime-состояние.

    Как и в Go, отказ API правил не валит вызов: подробность отдаётся по одной
    конфигурации, признак отсутствия состояния — ``runtime_state: false``
    (Go пишет warning в журнал).
    """
    if not rule_uid:
        raise ToolError("rule_uid is required for 'get' operation")
    resp = _util.grafana_request(ctx, "GET", f"{RULE_PATH}/{quote(rule_uid, safe='')}",
                                 args=args, what=f"get alert rule {rule_uid}")
    rule = _dict_or_raise(_json(resp), "get alert rule")
    detail: dict[str, Any] = {
        "uid": rule.get("uid") or rule_uid,
        "title": rule.get("title") or "",
        "folder_uid": rule.get("folderUID") or "",
        "rule_group": rule.get("ruleGroup") or "",
        "condition": rule.get("condition") or "",
        "data": rule.get("data") or [],
        "no_data_state": rule.get("noDataState"),
        "exec_err_state": rule.get("execErrState"),
        "for": rule.get("for"),
        "labels": rule.get("labels") or {},
        "annotations": rule.get("annotations") or {},
        "is_paused": rule.get("isPaused", False),
    }
    for src, dst in (("keepFiringFor", "keep_firing_for"),
                     ("notificationSettings", "notification_settings"),
                     ("provenance", "provenance")):
        if rule.get(src):
            detail[dst] = rule[src]
    opts = {"folder_uid": rule.get("folderUID") or "",
            "rule_group": rule.get("ruleGroup") or "",
            "limit_alerts": min(max(limit_alerts, DEFAULT_RULES_LIMIT), MAX_ALERTS_LIMIT)}
    try:
        state_resp = _util.grafana_request(
            ctx, "GET", RULES_PATH, params=query_params(opts, include_internal_labels=True),
            args=args, what="get runtime state for alert rule")
        groups = _dict_or_raise(_json(state_resp), "get runtime state").get("data") or {}
        for group in groups.get("groups") or []:
            for rule_row in group.get("rules") or []:
                if str(rule_row.get("uid") or "") == rule_uid:
                    detail["state"] = rule_row.get("state")
                    detail["health"] = rule_row.get("health")
                    detail["alerts"] = rule_row.get("alerts") or []
                    detail["runtime_state"] = True
                    break
    except McpgError:
        detail["runtime_state"] = False
    return _util.ok(detail, args).to_mcp()


def _rules_list_args(args: dict[str, Any]) -> tuple[dict[str, Any],
                                                    list[tuple[str, str, str]]]:
    selectors: list[tuple[str, str, str]] = []
    try:
        for text in args.get("label_selectors") or []:
            selectors.extend(parse_selector(str(text)))
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    opts = build_get_rules_opts(args, _str(args, "folder_uid"), _str(args, "rule_group"))
    return opts, selectors


def manage_rules_read_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``alerting_rules_read``: ``list`` | ``get`` | ``versions`` (только чтение)."""
    operation = _str(args, "operation")
    try:
        if operation == "list":
            return list_grafana_rules(ctx, args, *_rules_list_args(args))
        if operation == "get":
            return get_alert_rule_detail(ctx, args, _str(args, "rule_uid"),
                                         _int(args, "limit_alerts"))
        if operation == "versions":
            return get_rule_versions(ctx, args, _str(args, "rule_uid"))
    except ToolError as exc:
        raise _err("manageRulesRead", str(exc), args) from exc
    raise _err("manageRulesRead",
               f'unknown operation "{operation}", must be one of: list, get, versions', args)


def _validate_creation_target(args: dict[str, Any]) -> None:
    """Порт ``validateAlertingTarget``; datasource-создание ещё не портировано."""
    managed_by = _str(args, "managed_by")
    if managed_by and managed_by not in ("grafana", "datasource"):
        raise ToolError("managed_by must be grafana or datasource")
    if managed_by != "datasource" and _str(args, "datasource_uid"):
        raise ToolError("creating in datasource_uid requires explicit managed_by=datasource")
    if managed_by == "datasource":
        raise ToolError("managed_by=datasource for alert rules is not ported yet "
                        "(external Mimir/Cortex ruler path)")


def build_rule_body(args: dict[str, Any]) -> dict[str, Any]:
    """Тело правила для POST/PUT provisioning API (порт ``createAlertRule``)."""
    missing = [k for k in ("title", "rule_group", "folder_uid", "condition", "for",
                           "no_data_state", "exec_err_state") if not args.get(k)]
    if missing:
        raise ToolError("missing required fields for create/update: " + ", ".join(missing))
    if not args.get("data"):
        raise ToolError("data is required for create/update")
    body: dict[str, Any] = {
        "title": args["title"],
        "ruleGroup": args["rule_group"],
        "folderUID": args["folder_uid"],
        "condition": args["condition"],
        "data": args["data"],
        "noDataState": args["no_data_state"],
        "execErrState": args["exec_err_state"],
        "for": args["for"],
        "isPaused": _bool(args, "is_paused", False),
    }
    if args.get("org_id") is not None:
        body["orgID"] = _int(args, "org_id")
    for src, dst in (("annotations", "annotations"), ("labels", "labels"),
                     ("keep_firing_for", "keepFiringFor"),
                     ("notification_settings", "notificationSettings"),
                     ("record", "record")):
        if args.get(src):
            body[dst] = args[src]
    if args.get("missing_series_evals_to_resolve") is not None:
        body["missingSeriesEvalsToResolve"] = _int(args, "missing_series_evals_to_resolve")
    if _str(args, "rule_uid"):
        body["uid"] = _str(args, "rule_uid")
    return body


def _provenance_headers(args: dict[str, Any]) -> dict[str, str]:
    """Порт ``X-Disable-Provenance`` (по умолчанию ``true``)."""
    return {"X-Disable-Provenance": "true"} if _bool(args, "disable_provenance", True) else {}


def manage_rules_write_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``alerting_rules_write``: ``list|get|versions|create|update|delete``."""
    operation = _str(args, "operation")
    allowed = ("list", "get", "versions", "create", "update", "delete")
    try:
        _validate_creation_target(args)
        if operation == "list":
            return list_grafana_rules(ctx, args, *_rules_list_args(args))
        if operation == "get":
            return get_alert_rule_detail(ctx, args, _str(args, "rule_uid"),
                                         _int(args, "limit_alerts"))
        if operation == "versions":
            return get_rule_versions(ctx, args, _str(args, "rule_uid"))
        if operation == "delete":
            rule_uid = _str(args, "rule_uid")
            if not rule_uid:
                raise ToolError("rule_uid is required for 'delete' operation")
            _util.grafana_request(ctx, "DELETE", f"{RULE_PATH}/{quote(rule_uid, safe='')}",
                                  args=args, what=f"delete alert rule {rule_uid}",
                                  accept_status=(200, 202, 204))
            return _util.ok(f"Alert rule {rule_uid} deleted successfully", args).to_mcp()
        body = build_rule_body(args)
        if operation == "create":
            resp = _util.grafana_request(
                ctx, "POST", RULE_PATH, json_payload=body, args=args,
                what="create alert rule", extra_headers=_provenance_headers(args))
        else:
            rule_uid = _str(args, "rule_uid")
            if not rule_uid:
                raise ToolError("rule_uid is required for 'update' operation")
            resp = _util.grafana_request(
                ctx, "PUT", f"{RULE_PATH}/{quote(rule_uid, safe='')}", json_payload=body,
                args=args, what=f"update alert rule {rule_uid}",
                extra_headers=_provenance_headers(args))
    except ToolError as exc:
        raise _err("manageRulesReadWrite", str(exc), args) from exc
    return _util.ok(_dict_or_raise(_json(resp), "alert rule"), args).to_mcp()


# --- alerting_manage_routing / alerting_routing_write ------------------------

ROUTING_OPERATIONS = ("get_notification_policies", "get_contact_points",
                      "get_contact_point", "get_time_intervals", "get_time_interval")


def summarize_contact_points(items: list[Any], limit: int) -> list[dict[str, Any]]:
    """Порт ``summarizeContactPoints`` + ``applyLimitToContactPoints`` (без settings)."""
    size = limit or DEFAULT_LIST_CONTACT_POINTS_LIMIT
    out: list[dict[str, Any]] = []
    for item in items[:size]:
        if not isinstance(item, dict):
            continue
        row: dict[str, Any] = {"uid": item.get("uid") or "", "name": item.get("name") or ""}
        if item.get("type"):
            row["type"] = item["type"]
        out.append(row)
    return out


def manage_routing_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``alerting_manage_routing``: 5 get-операций (порт ``manageRouting``)."""
    operation = _str(args, "operation")
    try:
        if operation == "get_notification_policies":
            resp = _util.grafana_request(ctx, "GET", POLICY_TREE_PATH, args=args,
                                         what="get notification policies")
            return _util.ok(_json(resp), args).to_mcp()
        if operation == "get_contact_points":
            limit = _int(args, "limit")
            if limit < 0:
                raise ToolError(f"invalid limit: {limit}, must be >= 0")
            params = [("name", _str(args, "name"))] if _str(args, "name") else []
            resp = _util.grafana_request(ctx, "GET", CONTACT_POINTS_PATH, params=params,
                                         args=args, what="list contact points")
            return _util.list_result(
                "contact_points",
                summarize_contact_points(_list_or_raise(_json(resp), "list contact points"),
                                         limit), args).to_mcp()
        if operation == "get_contact_point":
            name = _str(args, "contact_point_title")
            if not name:
                raise ToolError("contact_point_title is required for "
                                "'get_contact_point' operation")
            resp = _util.grafana_request(ctx, "GET", CONTACT_POINTS_PATH,
                                         params=[("name", name)], args=args,
                                         what=f'get contact point "{name}"')
            items = _list_or_raise(_json(resp), "get contact point")
            if not items:
                raise ToolError(f'contact point "{name}" not found')
            return _util.ok(items, args).to_mcp()
        if operation == "get_time_intervals":
            resp = _util.grafana_request(ctx, "GET", MUTE_TIMINGS_PATH, args=args,
                                         what="get time intervals")
            items = _list_or_raise(_json(resp), "get time intervals")
            summary = [{"name": mt.get("name") or "",
                        "time_intervals": mt.get("timeIntervals") or []}
                       for mt in items if isinstance(mt, dict)]
            return _util.ok(summary, args).to_mcp()
        if operation == "get_time_interval":
            name = _str(args, "time_interval_name")
            if not name:
                raise ToolError("time_interval_name is required for "
                                "'get_time_interval' operation")
            resp = _util.grafana_request(ctx, "GET", f"{MUTE_TIMINGS_PATH}/{quote(name, safe='')}",
                                         args=args, what=f'get time interval "{name}"')
            return _util.ok(_json(resp), args).to_mcp()
    except ToolError as exc:
        raise _err("manageRouting", str(exc), args) from exc
    raise _err("manageRouting", f'unknown operation "{operation}", must be one of: '
               + ", ".join(ROUTING_OPERATIONS), args)


def validate_routing_write(args: dict[str, Any]) -> None:
    """Порт ``ManageRoutingWriteParams.validate`` (без datasource-ветки)."""
    managed_by = _str(args, "managed_by")
    if managed_by and managed_by not in ("grafana", "datasource"):
        raise ToolError("managed_by must be grafana or datasource")
    datasource_uid = _str(args, "datasource_uid")
    if managed_by != "datasource" and datasource_uid:
        raise ToolError("creating in datasource_uid requires explicit managed_by=datasource")
    if datasource_uid and (datasource_uid == "grafana"
                           or not CONTACT_POINT_UID_RE.fullmatch(datasource_uid)):
        raise ToolError("datasource_uid must be a valid external datasource UID, not grafana")
    if _str(args, "operation") != "create_contact_point":
        raise ToolError(f'unknown operation "{_str(args, "operation")}", must be '
                        "create_contact_point")
    if managed_by == "datasource":
        raise ToolError("managed_by=datasource for contact points is not ported yet "
                        "(external Mimir/Cortex Alertmanager path)")
    if not _str(args, "name").strip():
        raise ToolError("name is required for 'create_contact_point'")
    if not _str(args, "type").strip():
        raise ToolError("type is required for 'create_contact_point'")
    settings = args.get("settings")
    if not isinstance(settings, dict) or not settings:
        raise ToolError("settings must be a non-empty JSON object")
    uid = _str(args, "uid")
    if uid and not CONTACT_POINT_UID_RE.fullmatch(uid):
        raise ToolError("uid must contain 1 to 40 letters, digits, underscores or hyphens")


def manage_routing_write_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``alerting_routing_write``: ``create_contact_point`` → сводка без секретов."""
    try:
        validate_routing_write(args)
    except ToolError as exc:
        raise _err("manageRoutingWrite", str(exc), args) from exc
    body: dict[str, Any] = {
        "name": _str(args, "name"),
        "type": _str(args, "type"),
        "settings": args.get("settings") or {},
        "disableResolveMessage": _bool(args, "disable_resolve_message", False),
    }
    if _str(args, "uid"):
        body["uid"] = _str(args, "uid")
    resp = _util.grafana_request(ctx, "POST", CONTACT_POINTS_PATH, json_payload=body,
                                 args=args, what="create contact point",
                                 extra_headers=_provenance_headers(args))
    created = _dict_or_raise(_json(resp), "create contact point")
    summary: dict[str, Any] = {"uid": created.get("uid") or "",
                               "name": created.get("name") or ""}
    if created.get("type"):
        summary["type"] = created["type"]
    return _util.ok(summary, args).to_mcp()


# --- alerting_silences_read / alerting_silences_write ------------------------


def matcher_to_filter(matcher: dict[str, Any]) -> str:
    """Порт ``matcherToFilterString``: ``n="v"``, ``n=~"v"``, ``n!="v"``, ``n!~"v"``."""
    is_equal = matcher.get("isEqual")
    is_equal = True if is_equal is None else bool(is_equal)
    is_regex = bool(matcher.get("isRegex"))
    if is_regex and is_equal:
        operator = "=~"
    elif is_regex and not is_equal:
        operator = "!~"
    elif not is_regex and not is_equal:
        operator = "!="
    else:
        operator = "="
    name = str(matcher.get("name") or "")
    if not _LABEL_NAME_RE.fullmatch(name):
        raise ToolError(f"invalid matcher name {name!r}")
    return f"{name}{operator}{json.dumps(str(matcher.get('value') or ''), ensure_ascii=False)}"


def build_silence_filters(args: dict[str, Any]) -> list[str]:
    """Порт ``buildSilenceFilters``: ``rule_uid`` → ``__alert_rule_uid__="uid"`` + matchers."""
    filters: list[str] = []
    if _str(args, "rule_uid"):
        filters.append(matcher_to_filter({"name": RULE_UID_LABEL,
                                          "value": _str(args, "rule_uid")}))
    for matcher in args.get("matchers") or []:
        if not isinstance(matcher, dict):
            raise ToolError("matchers: ожидался массив объектов "
                            "{name, value, isRegex?, isEqual?}")
        filters.append(matcher_to_filter(matcher))
    return filters


def _require_silence_id(args: dict[str, Any], operation: str) -> str:
    silence_id = _str(args, "silence_id")
    if not silence_id:
        raise ToolError(f"silence_id is required for '{operation}' operation")
    return silence_id


def _require_rfc3339(args: dict[str, Any], key: str) -> str:
    value = _str(args, key)
    if not value:
        raise ToolError(f"{key} is required for 'create' and 'update'")
    if _util.parse_rfc3339(value) is None:
        raise ToolError(f"{key} must be RFC3339, e.g. '2026-07-11T10:00:00Z', got {value!r}")
    return value


def to_postable_silence(args: dict[str, Any]) -> dict[str, Any]:
    """Порт ``toPostableSilence``: тело Alertmanager v2 для create/update."""
    matchers = args.get("matchers") or []
    if not matchers:
        raise ToolError("matchers is required (at least one) for 'create' and 'update'")
    wire: list[dict[str, Any]] = []
    for matcher in matchers:
        if not isinstance(matcher, dict):
            raise ToolError("matchers: ожидался массив объектов "
                            "{name, value, isRegex?, isEqual?}")
        name = str(matcher.get("name") or "")
        if not _LABEL_NAME_RE.fullmatch(name):
            raise ToolError(f"invalid matcher name {name!r}")
        item: dict[str, Any] = {"name": name, "value": str(matcher.get("value") or ""),
                                "isRegex": bool(matcher.get("isRegex"))}
        if matcher.get("isEqual") is not None:
            item["isEqual"] = bool(matcher["isEqual"])
        wire.append(item)
    comment = _str(args, "comment")
    if not comment:
        raise ToolError("comment is required for 'create' and 'update'")
    return {
        "matchers": wire,
        "startsAt": _require_rfc3339(args, "starts_at"),
        "endsAt": _require_rfc3339(args, "ends_at"),
        "comment": comment,
        "createdBy": _str(args, "created_by") or DEFAULT_SILENCE_CREATED_BY,
    }


def _silences_request(ctx: ToolContext, args: dict[str, Any], method: str, path: str, *,
                      params: list[tuple[str, str]] | None = None, payload: Any = None,
                      what: str) -> Any:
    """Запрос к Alertmanager v2: любой 2xx — успех, пустое тело (DELETE) — ``None``."""
    resp = _util.grafana_request(ctx, method, path, params=params, json_payload=payload,
                                 args=args, what=what,
                                 accept_status=(200, 201, 202, 204))
    if resp.status == 204 or not resp.body:
        return None
    return _json(resp)


def _silences_dispatch(args: dict[str, Any], ctx: ToolContext, *, write: bool,
                       handler: str) -> Any:
    operation = _str(args, "operation")
    allowed = ("list", "get", "create", "update", "delete") if write else ("list", "get")
    if operation not in allowed:
        raise _err(handler, f'unknown operation "{operation}", must be one of: '
                   + ", ".join(allowed), args)
    try:
        if operation == "list":
            filters = build_silence_filters(args)
            data = _silences_request(ctx, args, "GET", f"{SILENCES_BASE}/silences",
                                     params=[("filter", f) for f in filters],
                                     what="failed to list silences")
            return _util.ok(data if data is not None else [], args).to_mcp()
        if operation == "get":
            silence_id = _require_silence_id(args, "get")
            data = _silences_request(ctx, args, "GET",
                                     f"{SILENCES_BASE}/silence/{quote(silence_id, safe='')}",
                                     what=f'failed to get silence "{silence_id}"')
            return _util.ok(data, args).to_mcp()
        if operation == "delete":
            silence_id = _require_silence_id(args, "delete")
            _silences_request(ctx, args, "DELETE",
                              f"{SILENCES_BASE}/silence/{quote(silence_id, safe='')}",
                              what=f'failed to delete silence "{silence_id}"')
            return _util.ok({"status": "deleted", "silence_id": silence_id}, args).to_mcp()
        body = to_postable_silence(args)
        if operation == "update":
            body["id"] = _require_silence_id(args, "update")
        data = _silences_request(ctx, args, "POST", f"{SILENCES_BASE}/silences",
                                 payload=body, what="failed to create/update silence")
    except ToolError as exc:
        raise _err(handler, str(exc), args) from exc
    return _util.ok(data if data is not None else {}, args).to_mcp()


def manage_silences_read_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``alerting_silences_read``: ``list`` | ``get`` (только чтение)."""
    return _silences_dispatch(args, ctx, write=False, handler="manageSilencesRead")


def manage_silences_write_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``alerting_silences_write``: ``list|get|create|update|delete``."""
    return _silences_dispatch(args, ctx, write=True, handler="manageSilencesReadWrite")


#: ключи привязки — имена Go-обработчиков из контрактов SDD
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "manageRulesRead": manage_rules_read_handler,
    "manageRulesReadWrite": manage_rules_write_handler,
    "manageRouting": manage_routing_handler,
    "manageRoutingWrite": manage_routing_write_handler,
    "manageSilencesRead": manage_silences_read_handler,
    "manageSilencesReadWrite": manage_silences_write_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику).

    Домен охватывает контракты двух модулей — ``alerting`` (``AddAlertingTools``)
    и ``unassigned`` (блок ``(нет)``): привязка идёт по обработчику, «чужие»
    контракты ``unassigned`` остаются заглушками.
    """
    _util.register_impls(registry, MODULES_WITH_FREE, HANDLERS, module_name or __name__)
    # контракты вне Go-домена (`unassigned`), чей обработчик реализован ЗДЕСЬ:
    # после прохода они зарегистрированы под модулем-носителем — переносим
    # привязку на домен, который реально отдал код (иначе продукт считает их
    # заглушками, а их код из таблицы в реестр не попадает). Заглушку на ЧУЖОЙ
    # контракт (``listDashboardVersions``) ставит домен Go-регистрации — её не берём.
    for contract in registry.contracts_of_module("unassigned"):
        key = (contract.go_handler or "").strip()
        if key not in HANDLERS:
            continue
        tool = registry.find(contract.name) if hasattr(registry, "find") else None
        if tool is None or not getattr(tool, "is_stub", True):
            continue
        if (getattr(tool, "module", "") or "").rsplit(".", 1)[-1] != MODULE:
            continue
        registry.rebind(contract.name, HANDLERS[key], module_name or __name__)
