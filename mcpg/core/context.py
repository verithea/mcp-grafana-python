"""Контекст вызова инструмента: конфигурация, org, фабрики клиентов.

Создаётся сервером на каждый вызов; обработчик получает его вторым аргументом.
Клиенты берутся из ``ClientCache`` (один клиент на ключ без секретов).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .cache_util import ClientCache, cache_key

if TYPE_CHECKING:  # pragma: no cover - только для типов
    from .config import Config


@dataclass
class ToolContext:
    cfg: "Config"
    org_id: int = 0
    cache: ClientCache = field(default_factory=ClientCache)
    request_id: str = ""

    def grafana(self) -> Any:
        from ..clients.grafana import GrafanaClient

        key = cache_key(self.cfg, self.org_id, "grafana")
        return self.cache.get_or_create(key, lambda: GrafanaClient(self.cfg))

    def prometheus(self) -> Any:
        from ..clients.prometheus import PrometheusClient

        key = cache_key(self.cfg, self.org_id, "prometheus")
        return self.cache.get_or_create(key, lambda: PrometheusClient(self.cfg))

    def loki(self) -> Any:
        from ..clients.loki import LokiClient

        key = cache_key(self.cfg, self.org_id, "loki")
        return self.cache.get_or_create(key, lambda: LokiClient(self.cfg))
