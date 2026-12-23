"""Клиент Loki через datasource-proxy Grafana.

Особенность (находка из оценки кода): у Loki приоритет путей ОБРАТНЫЙ
(proxy → resources, Go: ``tools/loki.go:72-74``) — сначала пробуется прокси-путь,
и только если он недоступен, используется resources-путь. Здесь приоритет
явно закодирован.

Сеть — только через ``HttpTransport``.
"""
from __future__ import annotations

from typing import Any

from ..core.config import Config
from .transport import HttpTransport


class LokiClient:
    def __init__(self, cfg: Config, transport: HttpTransport | None = None) -> None:
        self.cfg = cfg
        self.transport = transport or HttpTransport(cfg)

    @staticmethod
    def proxy_path(uid: str, api_path: str) -> str:
        return f"/api/datasources/proxy/uid/{uid}/loki/api/v1/{api_path.lstrip('/')}"

    @staticmethod
    def resources_path(uid: str, api_path: str) -> str:
        return f"/api/datasources/uid/{uid}/resources/loki/api/v1/{api_path.lstrip('/')}"

    def path_candidates(self, uid: str, api_path: str) -> list[str]:
        """Порядок путей: прокси первым, resources — вторым (как в Go)."""
        return [self.proxy_path(uid, api_path), self.resources_path(uid, api_path)]

    def query_range(
        self,
        uid: str,
        query: str,
        *,
        start: str | None = None,
        end: str | None = None,
        limit: int | None = None,
        org: int | None = None,
    ) -> Any:
        return self.transport.get_json(
            self.proxy_path(uid, "query_range"),
            params={"query": query, "start": start, "end": end, "limit": limit},
            org=org,
        )

    def labels(self, uid: str, *, org: int | None = None) -> Any:
        return self.transport.get_json(self.proxy_path(uid, "labels"), org=org)

    # --- методы рабочего слоя В1-6 (SDD loki §3) -------------------------------
    def _dual_get(self, uid: str, api_path: str, params: dict[str, Any], org: int | None) -> Any:
        """GET с приоритетом путей: прокси первым, ``resources`` — при 404/405 (как в Go)."""
        from ..core.errors import BackendError

        last: BackendError | None = None
        for path in self.path_candidates(uid, api_path):
            try:
                return self.transport.get_json(path, params=params, org=org)
            except BackendError as exc:
                last = exc
                if exc.status not in (404, 405):
                    raise
        raise last if last else BackendError("нет доступного пути Loki", status=404)

    def query_range_dual(
        self,
        uid: str,
        query: str,
        *,
        start: str | None = None,
        end: str | None = None,
        limit: int | None = None,
        direction: str | None = None,
        org: int | None = None,
    ) -> Any:
        """``query_range`` с приоритетом прокси (разбор ответа — в домене)."""
        return self._dual_get(
            uid,
            "query_range",
            {"query": query, "start": start, "end": end, "limit": limit, "direction": direction},
            org,
        )

    def label_names_dual(
        self,
        uid: str,
        *,
        matcher: str | None = None,
        start: str | None = None,
        end: str | None = None,
        org: int | None = None,
    ) -> Any:
        return self._dual_get(
            uid, "labels", {"query": matcher, "start": start, "end": end}, org
        )

    def label_values_dual(
        self,
        uid: str,
        *,
        label: str,
        matcher: str | None = None,
        start: str | None = None,
        end: str | None = None,
        org: int | None = None,
    ) -> Any:
        return self._dual_get(
            uid,
            f"label/{label}/values",
            {"query": matcher, "start": start, "end": end},
            org,
        )

    def index_stats(
        self,
        uid: str,
        *,
        query: str,
        start: str | None = None,
        end: str | None = None,
        org: int | None = None,
    ) -> Any:
        return self._dual_get(
            uid, "index/stats", {"query": query, "start": start, "end": end}, org
        )

    def patterns(
        self,
        uid: str,
        *,
        query: str,
        start: str | None = None,
        end: str | None = None,
        step: str | None = None,
        org: int | None = None,
    ) -> Any:
        return self._dual_get(
            uid, "patterns", {"query": query, "start": start, "end": end, "step": step}, org
        )
