"""Конфигурация порта: dataclass + разрешение из env/флагов.

Порядок разрешения (выше — приоритетнее):
    1) явные флаги CLI (``--grafana-url`` и т.п.);
    2) переменные окружения (``GRAFANA_URL``, ...);
    3) значения по умолчанию.

ВАЖНО (конфликт имён, урок зоны): этот модуль называется ``config``, но в домене
инструментов SDD есть ``mcpg/tools/config.py`` — сгенерированный модуль домена.
Поэтому НИКАКОЙ модуль пакета не должен делать ``from .config import ...`` внутри
``mcpg``: имя может быть перекрыто ``mcpg.tools.config``. Импортируется только
``from .core.config import ...`` (абсолютный путь), а методы конфигурации не
называются ``auth_mode``/``from_env``-подобными именами, совпадающими со
служебными.

Секреты (токены, пароли, ключи) в память/логи не попадают: ``masked()``
показывает только края значения.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from typing import Any

from .errors import ConfigError

_ENV_PREFIX = "GRAFANA_"


def _mask(value: str | None) -> str:
    if not value:
        return "<empty>"
    if len(value) <= 4:
        return "****"
    return value[:2] + "****" + value[-2:]


#: профили запуска продукта (З-3е, F-2); источник имён — ``mcpg_spec.PROFILES``
PROFILES_CONFIG = ("dmo", "plain", "ro", "default", "default-ro")


@dataclass
class Config:
    """Полная конфигурация сервера (по SDD Э-2 раздел «ядро»)."""

    # --- подключение к Grafana ------------------------------------------------
    url: str = ""
    api_key: str = ""  # GRAFANA_API_KEY (сервисный аккаунт-токен)
    basic_user: str = ""  # GRAFANA_USERNAME
    basic_password: str = ""  # GRAFANA_PASSWORD
    org_id: int = 0  # GRAFANA_ORG_ID (статический org)
    dynamic_multi_org: bool = False  # --dynamic-multi-org: аргумент orgId на вызов
    # --- безопасность ---------------------------------------------------------
    tls_skip_verify: bool = False  # GRAFANA_TLS_SKIP_VERIFY (небезопасно, для тестов)
    tls_ca_file: str = ""  # путь к CA-bundle
    allow_cross_origin_redirects: bool = False  # GRAFANA_ALLOW_CROSS_ORIGIN_REDIRECTS
    mcp_bearer_token: str = ""  # токен вызывающего MCP-клиента (--bearer-token)
    socks5_proxy: str = ""  # SOCKS5-прокси для исходящих запросов
    # --- транспорт и поведение ------------------------------------------------
    transport: str = "stdio"  # stdio | streamable-http (О-4 SDD: пока только stdio)
    listen: str = "127.0.0.1:8000"
    request_timeout_s: float = 30.0
    max_body_bytes: int = 8 * 1024 * 1024
    # --- телеметрия (О-6: выключена политикой) --------------------------------
    usagestats_enabled: bool = False
    otel_traces: bool = False
    # --- профиль запуска (З-3е, F-2) ------------------------------------------
    profile: str = "dmo"  # dmo | plain | ro: состав инструментов режима запуска
    # --- служебное ------------------------------------------------------------
    extra: dict[str, Any] = field(default_factory=dict)

    # --- валидация ------------------------------------------------------------
    def validate(self) -> None:
        from .url_validate import validate_grafana_url

        if not self.url:
            raise ConfigError("GRAFANA_URL не задан")
        validate_grafana_url(self.url)
        if self.basic_user and not self.basic_password:
            raise ConfigError("GRAFANA_USERNAME задан без GRAFANA_PASSWORD")
        if self.transport not in ("stdio", "streamable-http"):
            raise ConfigError(f"неизвестный транспорт: {self.transport}")
        if self.org_id < 0:
            raise ConfigError("GRAFANA_ORG_ID должен быть >= 0")
        if self.profile not in PROFILES_CONFIG:
            raise ConfigError(
                f"неизвестный профиль {self.profile!r}; допустимы: {', '.join(PROFILES_CONFIG)}")

    def auth_way(self) -> str:
        """Способ аутентификации к Grafana (заготовка, как в Go-версии)."""
        if self.api_key:
            return "api-key"
        if self.basic_user:
            return "basic"
        return "anonymous"

    def masked(self) -> dict[str, Any]:
        """Конфигурация для логов/отчётов — без значений секретов."""
        out: dict[str, Any] = {}
        for f in fields(self):
            v = getattr(self, f.name)
            if f.name in ("api_key", "basic_password", "mcp_bearer_token"):
                out[f.name] = _mask(v)
            else:
                out[f.name] = v
        return out


def _env(env: dict[str, str], name: str, default: str = "") -> str:
    return env.get(_ENV_PREFIX + name, default)


def _env_bool(env: dict[str, str], name: str, default: bool = False) -> bool:
    raw = env.get(_ENV_PREFIX + name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(env: dict[str, str], name: str, default: int = 0) -> int:
    raw = env.get(_ENV_PREFIX + name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{_ENV_PREFIX}{name} должен быть целым: {raw!r}") from exc


def config_from_env(env: dict[str, str] | None = None, **overrides: Any) -> Config:
    """Собрать ``Config`` из окружения и переопределений (флаги CLI выше env).

    ``env`` — подмена окружения для тестов; ``os.environ`` не изменяется.
    """
    e = dict(os.environ if env is None else env)
    cfg = Config(
        url=_env(e, "URL"),
        api_key=_env(e, "API_KEY"),
        basic_user=_env(e, "USERNAME"),
        basic_password=_env(e, "PASSWORD"),
        org_id=_env_int(e, "ORG_ID"),
        dynamic_multi_org=_env_bool(e, "DYNAMIC_MULTI_ORG"),
        tls_skip_verify=_env_bool(e, "TLS_SKIP_VERIFY"),
        tls_ca_file=_env(e, "TLS_CA_FILE") or _env(e, "CA_CERT"),
        allow_cross_origin_redirects=_env_bool(e, "ALLOW_CROSS_ORIGIN_REDIRECTS"),
        socks5_proxy=e.get("SOCKS5_PROXY", ""),
        usagestats_enabled=_env_bool(e, "USAGESTATS_ENABLED", False),
        otel_traces=_env_bool(e, "OTEL_TRACES", False),
    )
    for k, v in overrides.items():
        if v is None:
            continue
        if not hasattr(cfg, k):
            raise ConfigError(f"неизвестный параметр конфигурации: {k}")
        setattr(cfg, k, v)
    return cfg
