"""Кэш клиентов — порт ``client_cache.go`` (singleflight-семантика).

В Go клиенты к бэкендам создаются один раз на (URL, org, креды) и переиспользуются;
параллельные обращения за одним ключом схлопываются (singleflight). Python-версия
повторяет модель: ключ строится из несекретных признаков (URL, org, режим auth),
фабрика вызывается не более одного раза на ключ, конкурентные вызовы ждут один
результат.

Секретов в ключе нет: креды входят только через режим auth и имя пользователя.
Здесь — только механика кэша; фабрики клиентов живут в ``clients/``.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:  # pragma: no cover
    from .config import Config

T = TypeVar("T")


def cache_key(cfg: "Config", org_id: int = 0, kind: str = "grafana") -> tuple[Any, ...]:
    """Ключ кэша клиента: БЕЗ секретов (они входят через режим auth + org)."""
    return (kind, cfg.url, cfg.auth_way(), cfg.basic_user, org_id)


class ClientCache:
    """Потокобезопасный кэш клиентов с singleflight-семантикой."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight: dict[tuple[Any, ...], threading.Event] = {}
        self._items: dict[tuple[Any, ...], Any] = {}
        self._hits = 0
        self._misses = 0

    def get_or_create(self, key: tuple[Any, ...], factory: Callable[[], T]) -> T:
        with self._lock:
            if key in self._items:
                self._hits += 1
                return self._items[key]
            ev = self._inflight.get(key)
            if ev is None:
                ev = threading.Event()
                self._inflight[key] = ev
                owner = True
            else:
                owner = False
                self._misses += 1
        if not owner:
            ev.wait()
            with self._lock:
                return self._items[key]
        try:
            value = factory()
            with self._lock:
                self._items[key] = value
                self._misses += 1
            return value
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            ev.set()

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"items": len(self._items), "hits": self._hits, "misses": self._misses}
