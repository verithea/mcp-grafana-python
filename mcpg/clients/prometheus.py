"""Клиент Prometheus через datasource-proxy Grafana.

Важно (находка из оценки кода): ``query_prometheus`` идёт НЕ через ``/api/ds/query``,
а через датасорс-прокси ``/api/datasources/uid/{uid}/resources/api/v1/...``
(Go: ``tools/prom_backend.go:96-116``). Здесь этот путь и зафиксирован.

Сеть — только через ``HttpTransport``.
"""
from __future__ import annotations

from typing import Any

from ..core.config import Config
from .transport import HttpTransport


class PrometheusClient:
    def __init__(self, cfg: Config, transport: HttpTransport | None = None) -> None:
        self.cfg = cfg
        self.transport = transport or HttpTransport(cfg)

    @staticmethod
    def resources_path(uid: str, api_path: str) -> str:
        return f"/api/datasources/uid/{uid}/resources/api/v1/{api_path.lstrip('/')}"

    def query(self, uid: str, query: str, *, time: str | None = None, org: int | None = None) -> Any:
        return self.transport.get_json(
            self.resources_path(uid, "query"), params={"query": query, "time": time}, org=org
        )

    def query_range(
        self,
        uid: str,
        query: str,
        *,
        start: str | None = None,
        end: str | None = None,
        step: str | None = None,
        org: int | None = None,
    ) -> Any:
        return self.transport.get_json(
            self.resources_path(uid, "query_range"),
            params={"query": query, "start": start, "end": end, "step": step},
            org=org,
        )

    def series(self, uid: str, match: list[str], *, org: int | None = None) -> Any:
        return self.transport.get_json(
            self.resources_path(uid, "series"), params={"match[]": match}, org=org
        )

    # --- методы рабочего слоя В1-6 (SDD prometheus §3) -------------------------
    def metric_names(
        self,
        uid: str,
        *,
        limit: int | None = None,
        start: str | None = None,
        end: str | None = None,
        org: int | None = None,
    ) -> Any:
        """``/api/v1/label/__name__/values`` — имена метрик (пагинация на клиенте)."""
        return self.transport.get_json(
            self.resources_path(uid, "label/__name__/values"),
            params={"limit": limit, "start": start, "end": end},
            org=org,
        )

    def metric_metadata(
        self,
        uid: str,
        *,
        metric: str | None = None,
        limit: int | None = None,
        limit_per_metric: int | None = None,
        org: int | None = None,
    ) -> Any:
        """``/api/v1/metadata`` — метаданные метрик."""
        return self.transport.get_json(
            self.resources_path(uid, "metadata"),
            params={"metric": metric, "limit": limit, "limit_per_metric": limit_per_metric},
            org=org,
        )

    def label_names(
        self,
        uid: str,
        *,
        matches: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        org: int | None = None,
    ) -> Any:
        """``/api/v1/labels`` — имена меток."""
        return self.transport.get_json(
            self.resources_path(uid, "labels"),
            params={"match[]": matches, "start": start, "end": end},
            org=org,
        )

    def label_values(
        self,
        uid: str,
        *,
        label: str,
        matches: list[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        org: int | None = None,
    ) -> Any:
        """``/api/v1/label/<name>/values`` — значения метки."""
        return self.transport.get_json(
            self.resources_path(uid, f"label/{label}/values"),
            params={"match[]": matches, "start": start, "end": end},
            org=org,
        )
