"""Клиент Grafana HTTP API (``/api/...``). Заготовка В1: базовые методы.

Все запросы идут через ``HttpTransport`` (единственное место сети).
Доменные клиенты (alerting, dashboards и т.д.) добавляются в В2 по SDD-разделам.
"""
from __future__ import annotations

from typing import Any

from ..core.config import Config
from .transport import HttpTransport, HttpResponse


class GrafanaClient:
    """Минимальный клиент Grafana API для доказательства каркаса."""

    def __init__(self, cfg: Config, transport: HttpTransport | None = None) -> None:
        self.cfg = cfg
        self.transport = transport or HttpTransport(cfg)

    # --- базовые эндпоинты ---------------------------------------------------
    def health(self) -> HttpResponse:
        return self.transport.request("GET", "/api/health")

    def datasources(self, **params: Any) -> Any:
        return self.transport.get_json("/api/datasources", params=params or None)

    def datasource_by_uid(self, uid: str) -> Any:
        return self.transport.get_json(f"/api/datasources/uid/{uid}")

    def datasource_create(self, body: dict[str, Any]) -> Any:
        return self.transport.request("POST", "/api/datasources", json_body=body).json()

    def datasource_update(self, uid: str, body: dict[str, Any]) -> Any:
        return self.transport.request("PUT", f"/api/datasources/uid/{uid}", json_body=body).json()

    def datasource_health(self, uid: str) -> Any:
        """``GET /api/datasources/uid/<uid>/health`` — health-check datasource."""
        return self.transport.get_json(f"/api/datasources/uid/{uid}/health")

    def frontend_settings(self) -> Any:
        """``/api/frontend/settings`` — fallback-разрешение datasource-ов (SDD datasources §4)."""
        return self.transport.get_json("/api/frontend/settings")

    def dashboard_by_uid(self, uid: str, *, version: int | None = None) -> Any:
        params = {"version": version} if version is not None else None
        return self.transport.get_json(f"/api/dashboards/uid/{uid}", params=params)

    def search(self, **params: Any) -> Any:
        return self.transport.get_json("/api/search", params=params)

    def save_dashboard(self, body: dict[str, Any], *, org: int | None = None) -> Any:
        """``POST /api/dashboards/db`` — создать/обновить дашборд (``update_dashboard``)."""
        return self.transport.request("POST", "/api/dashboards/db", json_body=body, org=org).json()

    # --- аннотации (SDD annotations §2-§5) ------------------------------------
    def annotations_create(self, body: dict[str, Any], *, graphite: bool = False,
                           org: int | None = None) -> Any:
        path = "/api/annotations/graphite" if graphite else "/api/annotations"
        return self.transport.request("POST", path, json_body=body, org=org).json()

    def annotations_update(self, ann_id: int, body: dict[str, Any], *,
                           org: int | None = None) -> Any:
        return self.transport.request(
            "PUT", f"/api/annotations/{ann_id}", json_body=body, org=org
        ).json()

    def annotations_delete(self, ann_id: int, *, org: int | None = None) -> Any:
        return self.transport.request("DELETE", f"/api/annotations/{ann_id}", org=org).json()

    def annotations_query(self, params: dict[str, Any], *, org: int | None = None) -> Any:
        return self.transport.get_json("/api/annotations", params=params, org=org)

    def annotations_tags(self, params: dict[str, Any], *, org: int | None = None) -> Any:
        return self.transport.get_json("/api/annotations/tags", params=params, org=org)

    def api_request(
        self, method: str, path: str, *, body: Any = None, org: int | None = None,
        extra_headers: dict[str, str] | None = None,
        params: Any = None,
    ) -> HttpResponse:
        """Универсальный вызов API (для ``grafana_api_request``).

        Не-2xx ответ Grafana НЕ превращается в исключение — возвращается как есть
        (инструмент отдаёт ``{status, data}``; см. эталон api и находку в отчёте).
        """
        return self.transport.request(
            method.upper(), path, json_body=body, org=org, extra_headers=extra_headers,
            params=params, raise_for_status=False,
        )

    # --- папки (SDD folder §2) -------------------------------------------------
    def folders_create(self, body: dict[str, Any], *, org: int | None = None) -> Any:
        return self.transport.request("POST", "/api/folders", json_body=body, org=org).json()

    # --- инциденты (Grafana Incident API) --------------------------------------
    def incidents_list(self, params: Any = None, *, org: int | None = None) -> Any:
        return self.transport.get_json("/api/plugins/grafana-incident-app/resources/api/v1/IncidentsService.QueryIncidentPreviews",
                                       params=params, org=org)

    def incident_get(self, incident_id: str, *, org: int | None = None) -> Any:
        return self.transport.get_json(
            f"/api/plugins/grafana-incident-app/resources/api/v1/IncidentsService.GetIncident/{incident_id}",
            org=org)

    def incident_create(self, body: dict[str, Any], *, org: int | None = None) -> Any:
        return self.transport.request("POST",
                                      "/api/plugins/grafana-incident-app/resources/api/v1/IncidentsService.CreateIncident",
                                      json_body=body, org=org).json()

    def incident_update(self, incident_id: str, body: dict[str, Any], *,
                        org: int | None = None) -> Any:
        return self.transport.request("POST",
                                      f"/api/plugins/grafana-incident-app/resources/api/v1/IncidentsService.UpdateStatus/{incident_id}",
                                      json_body=body, org=org).json()

    def incident_add_activity(self, body: dict[str, Any], *, org: int | None = None) -> Any:
        return self.transport.request("POST",
                                      "/api/plugins/grafana-incident-app/resources/api/v1/ActivityService.AddActivity",
                                      json_body=body, org=org).json()

    def incident_custom_fields(self, params: Any = None, *, org: int | None = None) -> Any:
        return self.transport.get_json("/api/plugins/grafana-incident-app/resources/api/v1/IncidentsService.GetCustomFields",
                                       params=params, org=org)
