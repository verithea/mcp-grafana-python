"""Домен SDD ``oncall_routing`` (3 инструмента) — порт Go ``tools/oncall_routing.go``.

Публичный путь OnCall API (как у домена ``on_call``; прокси-путь плагина не
реализован — нет OBO-аутентификации): ``GET /api/v1/escalation_chains/`` (+
``.../{id}/`` и ``/escalation_policies/``), ``/integrations/`` (+ ``.../{id}/`` и
``/routes/``), ``/outgoing_webhooks/``. Контракты — ``mcpg_spec``; имена
инструментов в коде не дублируются (привязка по Go-обработчику).
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.context import ToolContext
from . import _util
from ._util import ToolError
from .on_call import _list_of, _page_params, oncall_request

MODULE = "on_call_routing"


def _opt(out: dict[str, Any], key: str, value: Any) -> None:
    """Как Go ``omitempty``: пустые строки/списки/ложные флаги не включаем."""
    if value not in (None, "", [], False, 0):
        out[key] = value


def oncall_escalation_policy(policy: dict[str, Any]) -> dict[str, Any]:
    """Порт ``OnCallEscalationPolicy`` (Go: snake_case → camelCase порта)."""
    if not isinstance(policy, dict):
        raise ToolError("OnCall escalation policy: ожидался JSON-объект политики")
    out: dict[str, Any] = {
        "id": policy.get("id", ""),
        "position": policy.get("position", 0) or 0,
        "type": policy.get("type", ""),
    }
    _opt(out, "important", policy.get("important"))
    _opt(out, "durationSeconds", policy.get("duration_seconds"))
    _opt(out, "userIds", policy.get("user_ids"))
    _opt(out, "scheduleId", policy.get("schedule_id"))
    _opt(out, "teamId", policy.get("team_id"))
    _opt(out, "userGroupId", policy.get("user_group_id"))
    _opt(out, "webhookId", policy.get("webhook_id"))
    _opt(out, "notifyIfTimeFrom", policy.get("notify_if_time_from"))
    _opt(out, "notifyIfTimeTo", policy.get("notify_if_time_to"))
    _opt(out, "numAlertsInWindow", policy.get("num_alerts_in_window"))
    _opt(out, "numMinutesInWindow", policy.get("num_minutes_in_window"))
    _opt(out, "severity", policy.get("severity"))
    return out


def oncall_escalation_chain(chain: dict[str, Any], *,
                            with_policies: bool = False) -> dict[str, Any]:
    """Порт ``OnCallEscalationChain``: ``policies`` — только для detail."""
    if not isinstance(chain, dict):
        raise ToolError("OnCall escalation chain: ожидался JSON-объект цепочки")
    out: dict[str, Any] = {
        "id": chain.get("id", ""),
        "name": chain.get("name", ""),
    }
    _opt(out, "teamId", chain.get("team_id"))
    if with_policies:
        out["policies"] = [oncall_escalation_policy(p) for p in chain.get("policies") or []]
    return out


def oncall_route(route: dict[str, Any]) -> dict[str, Any]:
    """Порт ``OnCallRoute`` (position/isDefault/filtering* / chain)."""
    if not isinstance(route, dict):
        raise ToolError("OnCall route: ожидался JSON-объект маршрута")
    out: dict[str, Any] = {
        "id": route.get("id", ""),
        "position": route.get("position", 0) or 0,
    }
    _opt(out, "isDefault", route.get("is_default"))
    _opt(out, "filteringTerm", route.get("filtering_term"))
    _opt(out, "filteringTermType", route.get("filtering_term_type"))
    _opt(out, "filteringLabels", route.get("filtering_labels"))
    _opt(out, "escalationChainId", route.get("escalation_chain_id"))
    _opt(out, "escalationChainName", route.get("escalation_chain_name"))
    return out


def oncall_integration(integration: dict[str, Any], *,
                       with_routes: bool = False) -> dict[str, Any]:
    """Порт ``OnCallIntegration``: ``routes`` — только для detail."""
    if not isinstance(integration, dict):
        raise ToolError("OnCall integration: ожидался JSON-объект интеграции")
    out: dict[str, Any] = {
        "id": integration.get("id", ""),
        "name": integration.get("name", ""),
        "type": integration.get("type", ""),
    }
    _opt(out, "teamId", integration.get("team_id"))
    if with_routes:
        out["routes"] = [oncall_route(r) for r in integration.get("routes") or []]
    else:
        default_route = integration.get("default_route")
        if isinstance(default_route, dict):
            _opt(out, "defaultRouteEscalationChainId",
                 default_route.get("escalation_chain_id"))
    return out


def oncall_outgoing_webhook(webhook: dict[str, Any]) -> dict[str, Any]:
    """Порт ``OnCallOutgoingWebhook`` (без target URL/заголовков/секретов)."""
    if not isinstance(webhook, dict):
        raise ToolError("OnCall outgoing webhook: ожидался JSON-объект вебхука")
    out: dict[str, Any] = {
        "id": webhook.get("id", ""),
        "name": webhook.get("name", ""),
        "triggerType": webhook.get("trigger_type", ""),
        "enabled": bool(webhook.get("enabled")),
    }
    _opt(out, "teamId", webhook.get("team_id"))
    _opt(out, "integrationIds", webhook.get("integration_ids"))
    _opt(out, "scheduleIds", webhook.get("schedule_ids"))
    return out


def _paged(ctx: ToolContext, args: dict[str, Any], path: str,
           params: dict[str, Any]) -> list[dict[str, Any]]:
    """Все страницы списка (Go ``for page := 1; ; page++`` по ``next``)."""
    items: list[dict[str, Any]] = []
    page = 1
    while True:
        query = dict(params)
        query["page"] = page
        body = _util.json_body(oncall_request(ctx, args, "GET", path, params=query,
                                              what=f"listing OnCall {path.strip('/')}"))
        chunk = [i for i in _list_of(body) if isinstance(i, dict)]
        items.extend(chunk)
        nxt = body.get("next") if isinstance(body, dict) else None
        if not nxt:
            break
        page += 1
    return items


def _chain_policies(ctx: ToolContext, args: dict[str, Any], chain_id: str) -> list[dict[str, Any]]:
    items = _paged(ctx, args, "/escalation_policies/", {"escalation_chain_id": chain_id})
    # OnCall, который старше фильтра escalation_chain_id, его игнорирует (Go: continue).
    return [p for p in items if str(p.get("escalation_chain_id", chain_id)) == chain_id]


def _integration_routes(ctx: ToolContext, args: dict[str, Any],
                        integration_id: str) -> list[dict[str, Any]]:
    items = _paged(ctx, args, "/routes/", {"integration_id": integration_id})
    items.sort(key=lambda r: int(r.get("position") or 0))
    names: dict[str, str] = {}
    for chain_id in {str(r.get("escalation_chain_id") or "") for r in items} - {""}:
        try:
            chain = _util.json_body(oncall_request(
                ctx, args, "GET", f"/escalation_chains/{_util.path_escape(chain_id)}/",
                what=f"getting OnCall escalation chain {chain_id}"))
            if isinstance(chain, dict):
                names[chain_id] = str(chain.get("name", ""))
        except Exception:  # noqa: BLE001 — имя — удобство; ID достаточно (Go)
            continue
    for position, route in enumerate(items):
        route["position"] = position
        if isinstance(route.get("escalation_chain_id"), str):
            name = names.get(route["escalation_chain_id"])
            if name:
                route["escalation_chain_name"] = name
    return items


def list_oncall_escalation_chains_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_oncall_escalation_chains``: chainId → одна с policies, иначе список."""
    chain_id = str(args.get("chainId") or "").strip()
    if chain_id:
        chain = _util.json_body(oncall_request(
            ctx, args, "GET", f"/escalation_chains/{_util.path_escape(chain_id)}/",
            what=f"getting OnCall escalation chain {chain_id}"))
        if not isinstance(chain, dict):
            raise ToolError("OnCall escalation chain: ожидался JSON-объект цепочки")
        chain = dict(chain)
        chain["policies"] = _chain_policies(ctx, args, chain_id)
        return _util.ok([oncall_escalation_chain(chain, with_policies=True)], args).to_mcp()
    params = _page_params(args)
    name = str(args.get("name") or "")
    if name:
        params["name"] = name
    body = _util.json_body(oncall_request(ctx, args, "GET", "/escalation_chains/",
                                          params=params or None,
                                          what="listing OnCall escalation chains"))
    return _util.ok([oncall_escalation_chain(c) for c in _list_of(body)], args).to_mcp()


def list_oncall_integrations_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_oncall_integrations``: integrationId → одна с routes, иначе список."""
    integration_id = str(args.get("integrationId") or "").strip()
    if integration_id:
        integration = _util.json_body(oncall_request(
            ctx, args, "GET", f"/integrations/{_util.path_escape(integration_id)}/",
            what=f"getting OnCall integration {integration_id}"))
        if not isinstance(integration, dict):
            raise ToolError("OnCall integration: ожидался JSON-объект интеграции")
        integration = dict(integration)
        integration["routes"] = _integration_routes(ctx, args, integration_id)
        return _util.ok([oncall_integration(integration, with_routes=True)], args).to_mcp()
    params = _page_params(args)
    name = str(args.get("name") or "")
    if name:
        params["name"] = name
    body = _util.json_body(oncall_request(ctx, args, "GET", "/integrations/",
                                          params=params or None,
                                          what="listing OnCall integrations"))
    return _util.ok([oncall_integration(i) for i in _list_of(body)], args).to_mcp()


def list_oncall_outgoing_webhooks_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_oncall_outgoing_webhooks``: список с фильтром ``name``/``page``."""
    params = _page_params(args)
    name = str(args.get("name") or "")
    if name:
        params["name"] = name
    body = _util.json_body(oncall_request(ctx, args, "GET", "/outgoing_webhooks/",
                                          params=params or None,
                                          what="listing OnCall outgoing webhooks"))
    return _util.ok([oncall_outgoing_webhook(w) for w in _list_of(body)], args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "listOnCallEscalationChains": list_oncall_escalation_chains_handler,
    "listOnCallIntegrations": list_oncall_integrations_handler,
    "listOnCallOutgoingWebhooks": list_oncall_outgoing_webhooks_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (по Go-обработчику контракта)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
