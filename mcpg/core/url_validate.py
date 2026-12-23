"""Валидация URL Grafana — порт ``validate_url.go``.

Go-версия отклоняет: пустой URL, не-http(s) схему, URL без хоста, embedded
userinfo (``http://user:pass@host``) — последнее, чтобы креды не попадали в логи.
Хвостовые слэши обрезаются (единая точка канонизации).
"""
from __future__ import annotations

from urllib.parse import urlsplit

from .errors import ConfigError


class InvalidGrafanaURLError(ConfigError):
    """URL Grafana недопустим (аналог ``ErrInvalidGrafanaURL``)."""


def validate_grafana_url(url: str) -> str:
    """Вернуть каноническую форму URL или бросить ``InvalidGrafanaURLError``."""
    u = (url or "").rstrip("/")
    if not u:
        raise InvalidGrafanaURLError("invalid Grafana URL: URL is empty")
    parts = urlsplit(u)
    if parts.scheme not in ("http", "https"):
        raise InvalidGrafanaURLError(
            f"invalid Grafana URL: scheme {parts.scheme!r} not allowed (must be http or https)"
        )
    if not parts.hostname:
        raise InvalidGrafanaURLError("invalid Grafana URL: URL has no host")
    if parts.username is not None or parts.password is not None:
        raise InvalidGrafanaURLError(
            "invalid Grafana URL: embedded credentials not allowed"
        )
    return u


def is_valid(url: str) -> bool:
    try:
        validate_grafana_url(url)
    except ConfigError:
        return False
    return True
