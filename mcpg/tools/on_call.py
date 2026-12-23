"""Домен SDD ``on_call`` (8 инструментов) — порт Go ``tools/oncall.go``.

Карта Go-источников (тег ``v2.0.2``, HEAD ``ba53f474``): ``tools/oncall.go`` —
``AddOnCallTools`` регистрирует 8 инструментов (7 read + 1 write):

    * ``list_oncall_schedules``     → ``GET /api/v1/schedules/`` (+ ``GET .../{id}/``);
    * ``get_oncall_shift``          → ``GET /api/v1/on_call_shifts/{id}/``;
    * ``get_current_oncall_users``  → ``GET /api/v1/schedules/{id}/`` + ``GET /api/v1/users/{id}/``;
    * ``list_oncall_teams``         → ``GET /api/v1/teams/``;
    * ``list_oncall_users``         → ``GET /api/v1/users/`` (+ ``GET .../{id}/``);
    * ``list_alert_groups``         → ``GET /api/v1/alert_groups/``;
    * ``get_alert_group``           → ``GET /api/v1/alert_groups/{id}/``;
    * ``update_alert_group``        → ``POST /api/v1/alert_groups/{id}/{action}`` (write).

**Адрес OnCall API.** Go берёт его из настроек плагина
(``GET /api/plugins/grafana-irm-app/settings`` → ``jsonData.onCallApiUrl``) и только
для публичного API-ключа; при OBO-токенах идёт прокси-путь плагина
(``useOncallProxy``). Порт работает на сервисном API-ключе (``PAPERTRAIL``-подобной
OBO-схемы в ядре нет), поэтому реализован **публичный путь**: адрес из настроек
плагина + ``Authorization: <api_key>`` (у Go это делает библиотека ``amixr`` из
``cfg.APIKey``). Пути — префикс ``/api/v1/`` на стороне OnCall-хоста
(``aapi.NewWithGrafanaURL`` ставит его сам).

Правила паритета (сверено по исходнику Go):

    * ответы — **сжатые модели Go** (``ScheduleSummary``, ``OnCallShift``,
      ``CurrentOnCallUsers``, ``OnCallTeam``, ``OnCallUser``, ``OnCallAlertGroup``),
      а не сырые ответы OnCall; поля собираются по тем же правилам
      (``shifts`` опускается, если Go-указатель пуст; ``interval``/``weekStart``/
      ``until``/``byDay`` — с умолчаниями ``deref*Or``);
    * ``get_current_oncall_users``: ошибка чтения пользователя **не валит** вызов —
      пользователь пропускается (как ``continue`` в Go);
    * список без элементов — пустой массив, а не ``null`` (Go: ``make([]T, 0, n)``);
    * ``update_alert_group``: состояние → действие (``acknowledged``→``acknowledge``,
      ``unacknowledged``→``unacknowledge``, ``resolved``→``resolve``,
      ``unresolved``→``unresolve``; текст отказа — Go дословно); после успешной
      записи состояние **перечитывается**, сбой чтения — ``stateWarning``, а не ошибка
      (запись уже совершена; ``updated=true`` остаётся);
    * ``startedAt`` у алерт-групп — два RFC3339 через ``_`` (формат Go-описания),
      передаётся как есть;
    * ``labels`` — повторяющийся параметр ``label`` (``key:value``);
    * ошибки сети/бэкенда — ``BackendError`` с текстом ``<what> returned status N: …``.

Осознанные отличия от Go (в отчёте пакета):

    * прокси-путь плагина (``/api/plugins/grafana-irm-app/resources/api/v1/...``)
      не реализован: в порте нет OBO-аутентификации, сервисный ключ идёт
      публичным API; выбор пути — отдельное решение Версты;
    * адрес OnCall кэшируется в контексте вызова (один ``GET /settings`` на вызов
      инструмента, а не на каждый HTTP-запрос);
    * SOCKS5-прокси и подмена транспорта у клиента OnCall (reflection в Go) — за
      транспортом ядра (``HttpTransport``), отдельного кода в домене нет.

Имя инструмента в коде не дублируется: привязка — по имени Go-обработчика
(``HANDLERS``, ``contract.go_handler``, тест S-9).
"""
from __future__ import annotations

from typing import Any, Callable

from ..clients.transport import HttpResponse
from ..core.context import ToolContext
from . import _util
from ._util import ToolError

MODULE = "on_call"

#: путь настроек плагина и ключ адреса OnCall API (Go ``getOnCallURLFromSettings``)
IRM_SETTINGS_PATH = "/api/plugins/grafana-irm-app/settings"
ONCALL_URL_KEY = "onCallApiUrl"
#: префикс публичного OnCall API (библиотека ``amixr`` ставит его сама)
ONCALL_API_PREFIX = "/api/v1"

#: состояние → действие OnCall (Go ``alertGroupActionForState``)
ALERT_GROUP_ACTIONS = {
    "acknowledged": "acknowledge",
    "unacknowledged": "unacknowledge",
    "resolved": "resolve",
    "unresolved": "unresolve",
}


# --- клиент OnCall -----------------------------------------------------------


def oncall_settings(ctx: ToolContext, args: dict[str, Any]) -> Any:
    """``GET /api/plugins/grafana-irm-app/settings`` (кэш — в ``ctx.extra``).

    Go ходит в настройки на каждый вызов; здесь — один раз на контекст вызова:
    адрес OnCall в пределах одного инструмента не меняется.
    """
    cache = getattr(ctx, "cache", None)
    key = "oncall_settings"
    if cache is not None and hasattr(cache, "get_or_create"):
        return cache.get_or_create(key, lambda: _fetch_settings(ctx, args))
    return _fetch_settings(ctx, args)


def _fetch_settings(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    resp = _util.grafana_request(ctx, "GET", IRM_SETTINGS_PATH, args=args,
                                 what="get OnCall settings")
    data = _util.json_body(resp)
    if not isinstance(data, dict):
        raise ToolError("get OnCall settings: ожидался JSON-объект настроек")
    return data


def oncall_base_url(ctx: ToolContext, args: dict[str, Any]) -> str:
    """Адрес OnCall API из настроек плагина (тексты ошибок — Go дословно).

    Go: ``unexpected status code from settings API: %d`` / ``OnCall API URL is not
    set in settings``; обёртка вызова — ``getting OnCall URL from settings: …``.
    """
    try:
        settings = oncall_settings(ctx, args)
    except ToolError as exc:
        raise ToolError(f"getting OnCall URL from settings: {exc}") from exc
    json_data = settings.get("jsonData") or {}
    if not isinstance(json_data, dict):
        raise ToolError("getting OnCall URL from settings: jsonData — не объект")
    url = str(json_data.get(ONCALL_URL_KEY) or "").strip().rstrip("/")
    if not url:
        raise ToolError("getting OnCall URL from settings: OnCall API URL is not set in settings")
    return url + ONCALL_API_PREFIX


def oncall_request(ctx: ToolContext, args: dict[str, Any], method: str, path: str,
                   *, params: dict[str, Any] | list[tuple[str, Any]] | None = None,
                   what: str = "OnCall request") -> HttpResponse:
    """Запрос к публичному OnCall API через транспорт ядра (одна точка сети).

    ``path`` — относительно ``/api/v1`` (``/schedules/`` и т.п.). Аутентификация
    OnCall — сервисный ключ Grafana (``Authorization``); заголовки ядра
    (``Accept``, ``User-Agent``, org) сохраняются.
    """
    base = oncall_base_url(ctx, args)
    headers = {"Authorization": _api_token(ctx)}
    return _util.absolute_request(ctx, method, base + path, params=params, args=args,
                                  what=what, extra_headers=headers)


def _api_token(ctx: ToolContext) -> str:
    """Ключ сервисного аккаунта (не секрет в коде: значение живёт в конфигурации)."""
    token = getattr(ctx.cfg, "api_key", "") or ""
    if not token:
        raise ToolError("getting OnCall client: API key is not configured")
    return token


# --- преобразования (порт Go: указатели → опущенные поля) ---------------------


def _deref_list(value: Any) -> list[Any] | None:
    """``derefStrSlice``: ``nil`` остаётся ``nil`` (поле опускается)."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return list(value)
    return None


def schedule_summary(schedule: dict[str, Any]) -> dict[str, Any]:
    """Порт ``ScheduleSummary``: ``id``, ``name``, ``teamId``, ``timezone``, ``shifts``."""
    if not isinstance(schedule, dict):
        raise ToolError("OnCall schedule: ожидался JSON-объект расписания")
    out: dict[str, Any] = {
        "id": schedule.get("id", ""),
        "name": schedule.get("name", ""),
        "teamId": schedule.get("team_id", ""),
        "timezone": schedule.get("time_zone", ""),
    }
    shifts = _deref_list(schedule.get("shifts"))
    if shifts is not None:
        out["shifts"] = shifts
    return out


def oncall_shift(shift: dict[str, Any]) -> dict[str, Any]:
    """Порт ``OnCallShift`` (``rotationStart`` = ``start`` — в amixr одно поле ``start``)."""
    if not isinstance(shift, dict):
        raise ToolError("OnCall shift: ожидался JSON-объект смены")
    try:
        interval = int(shift.get("interval") or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"OnCall shift: interval не целое {shift.get('interval')!r}") from exc
    return {
        "id": shift.get("id", ""),
        "name": shift.get("name", ""),
        "type": shift.get("type", ""),
        "priorityLevel": shift.get("level", 0) or 0,
        "shiftStart": shift.get("start", ""),
        "rotationStart": shift.get("start", ""),
        "frequency": shift.get("frequency", ""),
        "interval": interval,
        "byDay": list(shift.get("by_day") or []) if shift.get("by_day") is not None else [],
        "weekStart": shift.get("week_start") or "",
        "rollingUsers": list(shift.get("rolling_users") or []),
        "until": shift.get("until") or "",
    }


def oncall_user(user: dict[str, Any]) -> dict[str, Any]:
    """Порт ``OnCallUser``: ``id``, ``username``, ``email``, ``role``."""
    if not isinstance(user, dict):
        raise ToolError("OnCall user: ожидался JSON-объект пользователя")
    return {
        "id": user.get("id", ""),
        "username": user.get("username", ""),
        "email": user.get("email", ""),
        "role": user.get("role", ""),
    }


def oncall_team(team: dict[str, Any]) -> dict[str, Any]:
    """Порт ``OnCallTeam``: ``id``, ``name``, ``email``, ``avatarUrl``."""
    if not isinstance(team, dict):
        raise ToolError("OnCall team: ожидался JSON-объект команды")
    return {
        "id": team.get("id", ""),
        "name": team.get("name", ""),
        "email": team.get("email", ""),
        "avatarUrl": team.get("avatar_url", ""),
    }


def oncall_alert_group(ag: dict[str, Any], *, with_last_alert: bool = False
                       ) -> dict[str, Any]:
    """Порт ``OnCallAlertGroup``: поля Go-модели (``resolved_at`` без omitempty)."""
    if not isinstance(ag, dict):
        raise ToolError("OnCall alert group: ожидался JSON-объект алерт-группы")
    out: dict[str, Any] = {
        "id": ag.get("id", ""),
        "integrationId": ag.get("integration_id", ""),
        "alertsCount": ag.get("alerts_count", 0) or 0,
        "state": ag.get("state", ""),
        "createdAt": ag.get("created_at", "") or "",
        "resolvedAt": ag.get("resolved_at", "") or "",
        "acknowledgedAt": ag.get("acknowledged_at", "") or "",
        "title": ag.get("title", ""),
        "permalinks": dict(ag.get("permalinks") or {}),
    }
    if with_last_alert:
        out["lastAlert"] = ag.get("last_alert")
    return out


def _list_of(value: Any) -> list[Any]:
    """Элементы списка из ответа OnCall (Go: ``response.<Items>`` — массив)."""
    if isinstance(value, dict):
        items = value.get("results", value.get("items", value.get("data")))
    else:
        items = value
    if items is None:
        return []
    if not isinstance(items, list):
        raise ToolError("OnCall: ожидался JSON-массив элементов")
    return items


def _page_params(args: dict[str, Any]) -> dict[str, Any]:
    """``page`` → query-параметр (только положительный; у Go ``ListOptions.Page``)."""
    try:
        page = int(args.get("page") or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"page должен быть целым: {args.get('page')!r}") from exc
    return {"page": page} if page > 0 else {}


# --- инструменты -------------------------------------------------------------


def list_oncall_schedules_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_oncall_schedules``: список/одно расписание (``scheduleId``) со сводкой."""
    schedule_id = str(args.get("scheduleId") or "")
    if schedule_id:
        resp = oncall_request(ctx, args, "GET",
                              f"/schedules/{_util.path_escape(schedule_id)}/",
                              what=f"getting OnCall schedule {schedule_id}")
        return _util.ok([schedule_summary(_util.json_body(resp))], args).to_mcp()
    params = _page_params(args)
    team_id = str(args.get("teamId") or "")
    if team_id:
        params["team_id"] = team_id
    resp = oncall_request(ctx, args, "GET", "/schedules/", params=params or None,
                          what="listing OnCall schedules")
    items = _list_of(_util.json_body(resp))
    return _util.ok([schedule_summary(s) for s in items], args).to_mcp()


def get_oncall_shift_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``get_oncall_shift``: ``GET /on_call_shifts/{id}/`` → ``OnCallShift``."""
    shift_id = str(args.get("shiftId") or "").strip()
    if not shift_id:
        raise ToolError("shiftId is required")
    resp = oncall_request(ctx, args, "GET", f"/on_call_shifts/{_util.path_escape(shift_id)}/",
                          what=f"getting OnCall shift {shift_id}")
    return _util.ok(oncall_shift(_util.json_body(resp)), args).to_mcp()


def get_current_oncall_users_handler(args: dict[str, Any],
                                     ctx: ToolContext) -> dict[str, Any]:
    """``get_current_oncall_users``: ``on_call_now`` расписания → пользователи.

    Ошибка чтения отдельного пользователя не валит вызов (Go: ``continue``).
    """
    schedule_id = str(args.get("scheduleId") or "").strip()
    if not schedule_id:
        raise ToolError("scheduleId is required")
    resp = oncall_request(ctx, args, "GET", f"/schedules/{_util.path_escape(schedule_id)}/",
                          what=f"getting schedule {schedule_id}")
    schedule = _util.json_body(resp)
    if not isinstance(schedule, dict):
        raise ToolError("getting schedule: ожидался JSON-объект расписания")
    now_ids = list(schedule.get("on_call_now") or [])
    result: dict[str, Any] = {
        "scheduleId": schedule.get("id", ""),
        "scheduleName": schedule.get("name", ""),
        "users": [],
    }
    for user_id in now_ids:
        try:
            user_resp = oncall_request(
                ctx, args, "GET", f"/users/{_util.path_escape(user_id)}/",
                what=f"getting OnCall user {user_id}")
            result["users"].append(oncall_user(_util.json_body(user_resp)))
        except Exception:  # noqa: BLE001 — порт Go `continue`: пользователь пропускается
            continue
    return _util.ok(result, args).to_mcp()


def list_oncall_teams_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_oncall_teams``: ``GET /teams/`` → ``OnCallTeam[]``."""
    resp = oncall_request(ctx, args, "GET", "/teams/", params=_page_params(args) or None,
                          what="listing OnCall teams")
    items = _list_of(_util.json_body(resp))
    return _util.ok([oncall_team(t) for t in items], args).to_mcp()


def list_oncall_users_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_oncall_users``: ``userId`` → один, иначе список (``username``, ``page``)."""
    user_id = str(args.get("userId") or "")
    if user_id:
        resp = oncall_request(ctx, args, "GET", f"/users/{_util.path_escape(user_id)}/",
                              what=f"getting OnCall user {user_id}")
        return _util.ok([oncall_user(_util.json_body(resp))], args).to_mcp()
    params = _page_params(args)
    username = str(args.get("username") or "")
    if username:
        params["username"] = username
    resp = oncall_request(ctx, args, "GET", "/users/", params=params or None,
                          what="listing OnCall users")
    items = _list_of(_util.json_body(resp))
    return _util.ok([oncall_user(u) for u in items], args).to_mcp()


def list_alert_groups_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_alert_groups``: фильтры (``id``/``route_id``/``state``/``label``…).

    Имена параметров — Go ``aapi.ListAlertGroupOptions``: ``started_at`` —
    диапазон ``{start}_{end}``, ``labels`` — повторяющийся ``label``.
    """
    params: list[tuple[str, Any]] = []
    for arg_name, query_name in (("page", "page"), ("id", "id"), ("routeId", "route_id"),
                                 ("integrationId", "integration_id"),
                                 ("state", "state"), ("teamId", "team_id"),
                                 ("startedAt", "started_at"), ("name", "name")):
        value = args.get(arg_name)
        if arg_name == "page":
            value = _page_params(args).get("page")
        if value in (None, ""):
            continue
        params.append((query_name, value))
    labels = args.get("labels") or []
    if isinstance(labels, str):
        labels = [labels]
    for label in labels:
        if label:
            params.append(("label", label))
    resp = oncall_request(ctx, args, "GET", "/alert_groups/", params=params or None,
                          what="listing OnCall alert groups")
    items = _list_of(_util.json_body(resp))
    return _util.ok([oncall_alert_group(ag) for ag in items], args).to_mcp()


def get_alert_group_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``get_alert_group``: ``GET /alert_groups/{id}/``, включая ``lastAlert``."""
    group_id = str(args.get("alertGroupId") or "").strip()
    if not group_id:
        raise ToolError("alertGroupId is required")
    resp = oncall_request(ctx, args, "GET",
                          f"/alert_groups/{_util.path_escape(group_id)}/",
                          what=f"getting OnCall alert group {group_id}")
    return _util.ok(oncall_alert_group(_util.json_body(resp), with_last_alert=True),
                    args).to_mcp()


def alert_group_action_for_state(state: Any) -> str:
    """Порт ``alertGroupActionForState`` (текст отказа — Go дословно)."""
    key = str(state or "").strip().lower()
    action = ALERT_GROUP_ACTIONS.get(key)
    if action is None:
        raise ToolError(
            f'unsupported alert group state "{state}": expected acknowledged, '
            f"unacknowledged, resolved, or unresolved")
    return action


def update_alert_group_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``update_alert_group``: POST ``/{id}/{action}``, затем перечитывание состояния.

    Запись уже совершена к моменту чтения: сбой чтения уходит в ``stateWarning``
    (Go: ``the %s succeeded but the resulting state could not be read back …``),
    а не валит вызов — иначе вызывающий повторил бы уже выполненную мутацию.
    """
    group_id = str(args.get("alertGroupId") or "").strip()
    if not group_id:
        raise ToolError("alertGroupId is required")
    action = alert_group_action_for_state(args.get("state"))
    path = f"/alert_groups/{_util.path_escape(group_id)}/{action}"
    oncall_request(ctx, args, "POST", path, what=f"{action} OnCall alert group {group_id}")
    result: dict[str, Any] = {"alertGroupId": group_id, "action": action, "updated": True}
    try:
        read_resp = oncall_request(ctx, args, "GET",
                                   f"/alert_groups/{_util.path_escape(group_id)}/",
                                   what=f"getting OnCall alert group {group_id}")
        result["state"] = oncall_alert_group(_util.json_body(read_resp)).get("state", "")
    except Exception as exc:  # noqa: BLE001 — порт Go: stateWarning вместо ошибки
        result["stateWarning"] = (
            f"the {action} succeeded but the resulting state could not be read back "
            f"(does the caller have alert-groups:read?): {exc}")
    return _util.ok(result, args).to_mcp()


#: ключи привязки — имена Go-обработчиков из контрактов SDD
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "listOnCallSchedules": list_oncall_schedules_handler,
    "getOnCallShift": get_oncall_shift_handler,
    "getCurrentOnCallUsers": get_current_oncall_users_handler,
    "listOnCallTeams": list_oncall_teams_handler,
    "listOnCallUsers": list_oncall_users_handler,
    "listAlertGroups": list_alert_groups_handler,
    "getAlertGroup": get_alert_group_handler,
    "updateAlertGroup": update_alert_group_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
