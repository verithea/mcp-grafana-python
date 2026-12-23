"""Домен SDD ``admin`` (9 инструментов) — порт Go ``tools/admin.go``.

Карта Go-источников (тег ``v2.0.2``, HEAD ``ba53f474``): ``tools/admin.go`` —
``AddAdminTools`` регистрирует 9 read-инструментов:

    * ``listTeams``            → ``GET /api/teams/search`` (``query`` необязателен);
    * ``listUsersByOrg``       → ``GET /api/org/users/search`` (``query``/``perpage``/``page``);
    * ``listAllRoles``         → ``GET /api/access-control/roles`` (``delegatable``);
    * ``getRoleDetails``       → ``GET /api/access-control/roles/{roleUID}``;
    * ``getRoleAssignments``   → ``GET /api/access-control/roles/{roleUID}/assignments``;
    * ``listUserRoles``        → ``POST /api/access-control/users/roles/search``;
    * ``listTeamRoles``        → ``POST /api/access-control/teams/roles/search``;
    * ``getResourcePermissions`` → ``GET /api/access-control/{resource}/{resourceId}``;
    * ``getResourceDescription`` → ``GET /api/access-control/{resourceType}/description``.

Правила паритета (сверено по исходнику Go):

    * ответ — payload Go-модели **как есть** (``SearchTeamQueryResult``,
      ``SearchOrgUsersQueryResult``, ``RoleDTO``, ``RoleAssignmentsDTO``,
      ``map[string][]RoleDTO``, ``[]ResourcePermissionDTO``, ``Description``):
      поля не пересобираются, лишние не отбрасываются — так же, как домены
      ``folder``/``user`` пакета 2;
    * ``listUsersByOrg``: ``limit`` по умолчанию 100, потолок 1000, ``page``
      не меньше 1; в запрос уходят ``perpage``/``page`` (имена параметров Go),
      а не ``limit``/``page`` клиента OpenAPI;
    * ``listAllRoles``: ``delegatable=true`` уходит только при
      ``delegatableOnly=true`` (ложное значение не передаётся);
    * ``listUserRoles``/``listTeamRoles``: тела ``RolesSearchQuery`` —
      ``{"user_ids": [...]}`` / ``{"team_ids": [...]}`` (Go-теги модели,
      ``snake_case``); не-целые значения в списке ID → ``ToolError`` **до** сети;
    * ``getResourcePermissions``: при 404 текст Go-версии
      ``resource not found`` (``access_control.NewGetResourcePermissions``);
    * ошибки сети/бэкенда — ``BackendError`` с текстом ``<what> returned status N: …``
      (``_util.backend_error``);
    * org: ``X-Grafana-Org-Id`` ставит транспорт из ``orgId`` (динамический режим)
      или из статического ``org_id``.

Осознанные отличия от Go (в отчёте пакета):

    * ``getRoleDetails``/``getRoleAssignments``/``listUserRoles``/``listTeamRoles``
      при 404 отдают ``BackendError`` (статус 404, текст бэкенда), а Go —
      типизированную ошибку клиента OpenAPI; текст поэтому отличается;
    * кэш клиента OpenAPI у Go здесь не воспроизводится — каждый вызов идёт
      через ``_util.grafana_request`` (транспорт ядра, redirect-guard/TLS/лимит тела).

Имя инструмента в коде не дублируется: привязка к контракту — по имени
Go-обработчика (``HANDLERS``, ``contract.go_handler``, тест S-9).
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.context import ToolContext
from . import _util
from ._util import ToolError

MODULE = "admin"

#: умолчания Go (``defaultListUsersByOrgLimit`` / ``maxListUsersByOrgLimit``)
DEFAULT_USERS_LIMIT = 100
MAX_USERS_LIMIT = 1000


# --- общие помощники ---------------------------------------------------------


def _get_payload(ctx: ToolContext, path: str, args: dict[str, Any], what: str,
                 params: dict[str, Any] | None = None) -> Any:
    """GET к Grafana + разбор JSON; тело-словарь ``{"message": …}`` — ошибка бэкенда.

    Успешный ответ доменов admin — список или объект модели; пустой словарь
    (например ``{}`` вместо массива) считается ошибкой формы, а не «нет данных».
    """
    resp = _util.grafana_request(ctx, "GET", path, params=params or None, args=args,
                                 what=what)
    return _util.json_body(resp)


def _get_list(ctx: ToolContext, path: str, args: dict[str, Any], what: str,
              params: dict[str, Any] | None = None) -> list[Any]:
    """GET, ожидается JSON-массив (модели Go в этом домене — списки)."""
    data = _get_payload(ctx, path, args, what, params)
    if not isinstance(data, list):
        raise ToolError(f"{what}: ожидался JSON-массив, получено {type(data).__name__}")
    return data


def _post_json(ctx: ToolContext, path: str, body: dict[str, Any], args: dict[str, Any],
               what: str) -> Any:
    """POST с JSON-телом и разбором ответа (поиск ролей по ID)."""
    resp = _util.grafana_request(ctx, "POST", path, json_payload=body, args=args,
                                 what=what)
    return _util.json_body(resp)


def _id_list(value: Any, field: str) -> list[int]:
    """Список целых ID из аргумента; не-целые и пустой список — доменная ошибка.

    Go принимает ``[]int64``: пустой срез даёт пустой результат поиска, но
    ``null``/строка — отказ разбора тела запроса. Здесь — одна проверка до сети.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ToolError(f"{field} должен быть списком целых ID")
    out: list[int] = []
    for item in value:
        if isinstance(item, bool):
            raise ToolError(f"{field}: ожидались целые ID, получено {item!r}")
        try:
            out.append(int(item))
        except (TypeError, ValueError) as exc:
            raise ToolError(f"{field}: не целое значение {item!r}") from exc
    return out


# --- list_teams --------------------------------------------------------------


def list_teams_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_teams``: ``GET /api/teams/search`` → ``SearchTeamQueryResult``."""
    params: dict[str, Any] = {}
    query = str(args.get("query") or "")
    if query:
        params["query"] = query
    data = _get_payload(ctx, "/api/teams/search", args, "search teams", params)
    if not isinstance(data, dict):
        raise ToolError("search teams: ожидался JSON-объект результата поиска")
    return _util.ok(data, args).to_mcp()


# --- list_users_by_org -------------------------------------------------------


def list_users_by_org_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_users_by_org``: ``GET /api/org/users/search`` (``perpage``/``page``)."""
    try:
        limit = int(args.get("limit") or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"limit должен быть целым: {args.get('limit')!r}") from exc
    if limit <= 0:
        limit = DEFAULT_USERS_LIMIT
    if limit > MAX_USERS_LIMIT:
        limit = MAX_USERS_LIMIT
    try:
        page = int(args.get("page") or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"page должен быть целым: {args.get('page')!r}") from exc
    if page <= 0:
        page = 1
    params: dict[str, Any] = {"perpage": limit, "page": page}
    query = str(args.get("query") or "")
    if query:
        params["query"] = query
    data = _get_payload(ctx, "/api/org/users/search", args, "search users", params)
    if not isinstance(data, dict):
        raise ToolError("search users: ожидался JSON-объект результата поиска")
    return _util.ok(data, args).to_mcp()


# --- роли и права ------------------------------------------------------------


def list_all_roles_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_all_roles``: ``GET /api/access-control/roles`` (``delegatable``)."""
    params: dict[str, Any] = {}
    if args.get("delegatableOnly"):
        params["delegatable"] = "true"
    return _util.ok(_get_list(ctx, "/api/access-control/roles", args, "list all roles",
                              params), args).to_mcp()


def _role_uid(args: dict[str, Any]) -> str:
    uid = str(args.get("roleUID") or "").strip()
    if not uid:
        raise ToolError("roleUID is required")
    return uid


def get_role_details_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``get_role_details``: ``GET /api/access-control/roles/{roleUID}`` → ``RoleDTO``."""
    uid = _role_uid(args)
    data = _get_payload(ctx, f"/api/access-control/roles/{_util.path_escape(uid)}", args,
                        "get role details")
    if not isinstance(data, dict):
        raise ToolError("get role details: ожидался JSON-объект роли")
    return _util.ok(data, args).to_mcp()


def get_role_assignments_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``get_role_assignments``: ``…/roles/{roleUID}/assignments`` → ``RoleAssignmentsDTO``."""
    uid = _role_uid(args)
    path = f"/api/access-control/roles/{_util.path_escape(uid)}/assignments"
    data = _get_payload(ctx, path, args, "get role assignments")
    if not isinstance(data, dict):
        raise ToolError("get role assignments: ожидался JSON-объект назначений")
    return _util.ok(data, args).to_mcp()


def list_user_roles_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_user_roles``: ``POST …/users/roles/search`` с ``{"user_ids": [...]}``."""
    ids = _id_list(args.get("userIds"), "userIds")
    data = _post_json(ctx, "/api/access-control/users/roles/search", {"user_ids": ids},
                      args, "list user roles")
    if not isinstance(data, dict):
        raise ToolError("list user roles: ожидался JSON-объект «ID → роли»")
    return _util.ok(data, args).to_mcp()


def list_team_roles_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_team_roles``: ``POST …/teams/roles/search`` с ``{"team_ids": [...]}``."""
    ids = _id_list(args.get("teamIds"), "teamIds")
    data = _post_json(ctx, "/api/access-control/teams/roles/search", {"team_ids": ids},
                      args, "list team roles")
    if not isinstance(data, dict):
        raise ToolError("list team roles: ожидался JSON-объект «ID → роли»")
    return _util.ok(data, args).to_mcp()


def get_resource_permissions_handler(args: dict[str, Any],
                                     ctx: ToolContext) -> dict[str, Any]:
    """``get_resource_permissions``: ``GET /api/access-control/{resource}/{resourceId}``.

    Оба аргумента обязательны (проверка до сети); 404 — доменная ошибка с
    текстом Go-версии ``resource not found``.
    """
    resource = str(args.get("resource") or "").strip()
    resource_id = str(args.get("resourceId") or "").strip()
    if not resource:
        raise ToolError("resource is required")
    if not resource_id:
        raise ToolError("resourceId is required")
    path = f"/api/access-control/{_util.path_escape(resource)}/{_util.path_escape(resource_id)}"
    resp = _util.grafana_request(ctx, "GET", path, args=args,
                                 what="get resource permissions", accept_status=(404,))
    if resp.status == 404:
        raise ToolError("resource not found")
    data = _util.json_body(resp)
    if not isinstance(data, list):
        raise ToolError("get resource permissions: ожидался JSON-массив прав")
    return _util.ok(data, args).to_mcp()


def get_resource_description_handler(args: dict[str, Any],
                                     ctx: ToolContext) -> dict[str, Any]:
    """``get_resource_description``: ``GET /api/access-control/{resourceType}/description``."""
    resource_type = str(args.get("resourceType") or "").strip()
    if not resource_type:
        raise ToolError("resourceType is required")
    path = f"/api/access-control/{_util.path_escape(resource_type)}/description"
    data = _get_payload(ctx, path, args, "get resource description")
    if not isinstance(data, dict):
        raise ToolError("get resource description: ожидался JSON-объект описания")
    return _util.ok(data, args).to_mcp()


#: ключи привязки — имена Go-обработчиков из контрактов SDD (не имена инструментов)
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "listTeams": list_teams_handler,
    "listUsersByOrg": list_users_by_org_handler,
    "listAllRoles": list_all_roles_handler,
    "getRoleDetails": get_role_details_handler,
    "getRoleAssignments": get_role_assignments_handler,
    "listUserRoles": list_user_roles_handler,
    "listTeamRoles": list_team_roles_handler,
    "getResourcePermissions": get_resource_permissions_handler,
    "getResourceDescription": get_resource_description_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
