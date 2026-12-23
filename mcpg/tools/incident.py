"""Модуль домена incident (домен Go AddIncidentTools, 5 инструментов).

Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/incident.go`` поверх API плагина Grafana Incident
(префикс ``/api/plugins/grafana-incident-app/resources/api/v1``). Пути и тела
собраны по контрактам снапшота (провенанс ``tools/incident.go:150-379``);
сверка с Go по строкам — задание Ариадне (исходники Go вне рабочего дерева).
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddIncidentTools'
MODULE = 'incident'

TOOL_COUNT = 6
GO_LOCATIONS = (
    'tools/incident.go' + ':' + '247',
    'tools/incident.go' + ':' + '215',
    'tools/incident.go' + ':' + '287',
    'tools/incident.go' + ':' + '150',
    'tools/incident.go' + ':' + '379',
)

API = "/api/plugins/grafana-incident-app/resources/api/v1"


def _str_arg(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    return "" if value is None else str(value)


def _require(args: dict[str, Any], key: str, what: str) -> str:
    value = _str_arg(args, key).strip()
    if not value:
        raise _util.ToolError(f"'{key}' is required {what}")
    return value


def create_incident_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``createIncident``: новый инцидент (roomPrefix обязателен в схеме)."""
    body: dict[str, Any] = {
        "title": _require(args, "title", "for incident creation"),
        "severity": _require(args, "severity", "for incident creation"),
        "roomPrefix": _require(args, "roomPrefix", "for incident creation"),
    }
    for key in ("status", "attachUrl", "attachCaption", "isDrill", "labels", "customFields"):
        if args.get(key) not in (None, "", []):
            body[key] = args[key]
    resp = _util.grafana_request(ctx, "POST", f"{API}/IncidentsService.CreateIncident",
                                 json_payload=body, args=args, what="create incident")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def get_incident_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``getIncident``: один инцидент по ID."""
    incident_id = _require(args, "id", "to get an incident")
    resp = _util.grafana_request(
        ctx, "GET", f"{API}/IncidentsService.GetIncident/{_util.path_escape(incident_id)}",
        args=args, what="get incident")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def list_incidents_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``listIncidents``: предпросмотры инцидентов с фильтрами статуса и лимита."""
    params: list[tuple[str, Any]] = []
    for key in ("status", "drill"):
        value = args.get(key)
        if value not in (None, ""):
            params.append((key, "true" if value is True else
                           "false" if value is False else str(value)))
    limit = args.get("limit")
    if limit not in (None, ""):
        params.append(("limit", int(limit)))
    if args.get("includeCustomFields"):
        params.append(("includeCustomFields", "true"))
    resp = _util.grafana_request(
        ctx, "GET", f"{API}/IncidentsService.QueryIncidentPreviews",
        params=params or None, args=args, what="list incidents")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def update_incident_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``updateIncident``: смена статуса/полей инцидента по ID."""
    incident_id = _require(args, "incidentId", "to update an incident")
    body: dict[str, Any] = {"incidentID": incident_id}
    for key in ("status", "title", "severity", "customFields"):
        if args.get(key) not in (None, "", {}):
            body[key] = args[key]
    resp = _util.grafana_request(
        ctx, "POST",
        f"{API}/IncidentsService.UpdateStatus/{_util.path_escape(incident_id)}",
        json_payload=body, args=args, what="update incident")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def add_activity_to_incident_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``addActivityToIncident``: заметка в таймлайн инцидента."""
    incident_id = _require(args, "incidentId", "to add an activity")
    body: dict[str, Any] = {
        "incidentID": incident_id,
        "activityItem": {"body": _require(args, "body", "for an activity")},
    }
    if args.get("eventTime") not in (None, ""):
        body["eventTime"] = args["eventTime"]
    resp = _util.grafana_request(ctx, "POST", f"{API}/ActivityService.AddActivity",
                                 json_payload=body, args=args, what="add activity to incident")
    return _util.ok(_util.json_body(resp), args).to_mcp()


def _incident_field_definition(field: dict[str, Any]) -> dict[str, Any]:
    options = []
    for opt in field.get("selectoptions") or field.get("selectOptions") or []:
        options.append({"uuid": str(opt.get("uuid") or ""),
                        "label": str(opt.get("label") or ""),
                        **({"value": str(opt["value"])} if opt.get("value") else {}),
                        **({"description": str(opt["description"])}
                           if opt.get("description") else {})})
    return {"uuid": str(field.get("uuid") or ""),
            "name": str(field.get("name") or ""),
            "type": str(field.get("type") or ""),
            **({"description": str(field["description"])}
               if field.get("description") else {}),
            "required": bool(field.get("required")),
            "archived": bool(field.get("archived")),
            **({"options": options} if options else {})}


def list_incident_custom_fields_handler(args: dict[str, Any], ctx: ToolContext) -> Any:
    """``listIncidentCustomFields``: определения кастомных полей инцидентов."""
    resp = _util.grafana_request(
        ctx, "POST", f"{API}/FieldsService.GetFields",
        json_payload={"domainName": "incident"}, args=args,
        what="incident custom fields")
    data = _util.json_body(resp) or {}
    fields = []
    for field in data.get("fields") or []:
        if field.get("archived") and not args.get("includeArchived"):
            continue
        fields.append(_incident_field_definition(field))
    return _util.ok({"fields": fields}, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "addActivityToIncident": add_activity_to_incident_handler,
    "createIncident": create_incident_handler,
    "getIncident": get_incident_handler,
    "listIncidents": list_incidents_handler,
    "listIncidentCustomFields": list_incident_custom_fields_handler,
    "updateIncident": update_incident_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
