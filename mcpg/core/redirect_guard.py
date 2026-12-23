"""Redirect-guard — порт ``redirect_guard.go``.

Grafana-клиент не должен автоматически уходить на другой origin вместе с
добавленными кредами. Правило: переход разрешён только при том же
(scheme, host, port); иначе — ошибка с просьбой указать конечный URL Grafana
или включить ``GRAFANA_ALLOW_CROSS_ORIGIN_REDIRECTS`` в доверенной среде.

Здесь — чистая логика сравнения origin (сети нет). Сам HTTP-слой использует
``is_allowed_redirect`` в ``clients/transport.py``.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from .errors import BackendError

_DEFAULT_PORTS = {"http": "80", "https": "443"}


def origin_of(url: str) -> str:
    """Origin (scheme://host:port) без пути/кредов — безопасно для логов."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname}"


def origin_parts(url: str) -> tuple[str, str, str] | None:
    """(scheme, host, port) с нормализацией; ``None`` — URL не http(s) или без хоста."""
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    host = parts.hostname
    if scheme not in ("http", "https") or not host:
        return None
    port = parts.port
    if port is None:
        port_s = _DEFAULT_PORTS[scheme]
    elif 1 <= port <= 65535:
        port_s = str(port)
    else:
        return None
    return scheme, host.lower(), port_s


def same_origin(a: str, b: str) -> bool:
    pa, pb = origin_parts(a), origin_parts(b)
    return pa is not None and pa == pb


def check_redirect(previous_url: str, next_url: str, *, allow_cross_origin: bool = False) -> None:
    """Проверить допустимость редиректа; бросить ``BackendError`` при запрете."""
    if allow_cross_origin:
        return
    if same_origin(previous_url, next_url):
        return
    raise BackendError(
        "refusing cross-origin redirect from Grafana client "
        f"({origin_of(previous_url)} -> {origin_of(next_url)}): "
        "set GRAFANA_URL to Grafana's final URL (see root_url), "
        "or enable GRAFANA_ALLOW_CROSS_ORIGIN_REDIRECTS in a trusted environment"
    )
