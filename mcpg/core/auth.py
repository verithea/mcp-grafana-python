"""Auth — заготовки моделей аутентификации.

Две независимые модели (как в Go-версии):
    1) аутентификация КЛИЕНТА к MCP-серверу (``caller-auth``): предъявленный
       Bearer-токен сравнивается с ожидаемым за постоянное время; при успехе
       заголовок ``Authorization`` снимается, чтобы токен вызывающего НЕ утекал
       в Grafana и не попадал в ключ кэша клиентов;
    2) аутентификация СЕРВЕРА к Grafana: API-key (``Authorization: Bearer``) или
       basic (``Authorization: Basic``), либо «без кред» (anonymous).

Реализация — заготовки с проверяемой логикой (без сети). Полный порт
HTTP-middleware — этап В2/Дедал; здесь фиксируются заголовки и правила.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .errors import AuthError

if TYPE_CHECKING:  # pragma: no cover - только для типов
    from .config import Config

BEARER_PREFIX = "bearer "


# --- 1. Аутентификация вызывающего (caller-auth) -------------------------------


def _sha256(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def bearer_from_headers(headers: dict[str, str]) -> str:
    """Извлечь токен из ``Authorization: Bearer ...`` (схема — без регистра)."""
    for k, v in headers.items():
        if k.lower() == "authorization":
            h = (v or "").strip()
            if len(h) < len(BEARER_PREFIX) or h[: len(BEARER_PREFIX)].lower() != BEARER_PREFIX:
                return ""
            return h[len(BEARER_PREFIX) :].strip()
    return ""


@dataclass
class CallerAuth:
    """Проверка токена вызывающего (constant-time, как sha256+subtle в Go)."""

    expected: str = ""

    def authenticate(self, headers: dict[str, str]) -> dict[str, str]:
        """Вернуть заголовки без ``Authorization`` либо бросить ``AuthError``."""
        if not self.expected:
            raise AuthError("server misconfigured: empty auth token")
        token = bearer_from_headers(headers)
        if not token:
            raise AuthError("missing bearer token")
        ok = hmac.compare_digest(_sha256(token), _sha256(self.expected))
        if not ok:
            raise AuthError("invalid bearer token")
        return {k: v for k, v in headers.items() if k.lower() != "authorization"}

    @classmethod
    def from_config(cls, cfg: "Config") -> "CallerAuth":
        return cls(expected=cfg.mcp_bearer_token)


# --- 2. Аутентификация порта к Grafana ---------------------------------------


def grafana_auth_headers(cfg: "Config") -> dict[str, str]:
    """Заголовки аутентификации к Grafana по режиму ``cfg.auth_way()``.

    Метод конфигурации называется ``auth_way`` (а не ``auth_mode``) намеренно:
    в домене инструментов SDD есть модуль ``mcpg/tools/config.py`` — имя
    ``.config`` внутри пакета ``mcpg.core`` может быть перекрыто подпакетом
    ``mcpg.tools.config`` при неаккуратном импорте (урок зоны «конфликт имён»).

    Токен вызывающего сюда не попадает никогда (он снимается caller-auth).
    """
    mode = cfg.auth_way()
    if mode == "api-key":
        return {"Authorization": f"Bearer {cfg.api_key}"}
    if mode == "basic":
        raw = f"{cfg.basic_user}:{cfg.basic_password}".encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}
    return {}


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    """Копия заголовков с маскированием секретов — для логов и отчётов."""
    out = {}
    for k, v in headers.items():
        if k.lower() in ("authorization", "x-api-key", "cookie"):
            out[k] = "****"
        else:
            out[k] = v
    return out
