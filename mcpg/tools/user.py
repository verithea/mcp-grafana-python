"""Домен SDD ``user`` (1 инструмент) — порт Go ``tools/user.go`` + ``orgid.go``.

Карта Go-источников (тег ``v2.0.2``):
    * ``tools/user.go`` — ``getUserInfo``: ``UserInfo`` + ``usage`` (только при
      >1 организации);
    * ``orgid.go`` — ``CurrentUserInfo`` (``GET /api/user``, текущий org из
      ``GET /api/org``, организации из ``GET /api/user/orgs``) и
      ``multiOrgUsage`` (текст подсказки зависит от ``--dynamic-multi-org``).

Отличие от Go, осознанное: если ``/api/org`` недоступен, текущим org считается
org вызова (аргумент ``orgId`` / статический ``org_id`` конфигурации), а при
``org_id == 0`` — ``orgId`` из ``GET /api/user`` (в Go: ``cfg.OrgID``).
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.context import ToolContext
from ..core.errors import McpgError
from . import _util
from ._util import ToolError

MODULE = "user"


def multi_org_usage(current_org_id: int, dynamic_multi_org: bool) -> str:
    """Порт ``multiOrgUsage``: как адресовать конкретную организацию."""
    if dynamic_multi_org:
        return ("Per-call organization selection is enabled: pass orgId=<id> (one of the ids "
                "in 'orgs') to any tool to target that organization for a single call. "
                f"Calls without orgId use org {current_org_id}.")
    return (f"This connection targets org {current_org_id} for every call. To work in a "
            "different organization, either set GRAFANA_ORG_ID=<id> (or send the "
            "X-Grafana-Org-Id header) for that org and reconnect, or start mcp-grafana with "
            "--dynamic-multi-org to select an org per call via an orgId argument.")


def _get_json(ctx: ToolContext, path: str, args: dict[str, Any], what: str,
              allow_fail: bool = False) -> Any:
    try:
        resp = _util.grafana_request(ctx, "GET", path, args=args, what=what)
        return _util.json_body(resp)
    except McpgError:
        if allow_fail:
            return None
        raise


def list_user_orgs(ctx: ToolContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    """Порт ``ListUserOrgs``: ``GET /api/user/orgs`` → ``[{orgId, name, role}]``."""
    data = _get_json(ctx, "/api/user/orgs", args, "list user orgs")
    if not isinstance(data, list):
        return []
    out = []
    for org in data:
        if not isinstance(org, dict):
            continue
        out.append({"orgId": org.get("orgId"), "name": org.get("name"),
                    "role": org.get("role")})
    return out


def user_info_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``user_info``: идентичность + организации + подсказка по переключению org."""
    user = _get_json(ctx, "/api/user", args, "get user info")
    if not isinstance(user, dict):
        raise ToolError("get user info: ожидался JSON-объект пользователя")

    org = _get_json(ctx, "/api/org", args, "resolve connection org", allow_fail=True)
    current_org = 0
    if isinstance(org, dict) and org.get("id"):
        current_org = int(org["id"])
    if current_org <= 0:
        current_org = _util.org_of(ctx, args)
    if current_org <= 0 and user.get("orgId"):
        current_org = int(user["orgId"])

    info: dict[str, Any] = {"isGrafanaAdmin": bool(user.get("isGrafanaAdmin")),
                            "currentOrgId": current_org}
    for key in ("login", "email", "name"):
        if user.get(key):
            info[key] = user[key]
    try:
        info["orgs"] = list_user_orgs(ctx, args)
    except McpgError:
        info["orgs"] = []
    if len(info["orgs"]) > 1:
        info["usage"] = multi_org_usage(current_org,
                                        bool(getattr(ctx.cfg, "dynamic_multi_org", False)))
    return _util.ok(info, args).to_mcp()


#: ключ привязки — имя Go-обработчика из контракта SDD
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "getUserInfo": user_info_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструмент домена (реализация — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
