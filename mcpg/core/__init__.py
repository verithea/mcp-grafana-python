"""core — ядро порта: конфигурация, флаги, auth, orgid, TLS, redirect-guard,
url-validate, кэш клиентов, обработка ошибок.

Сетевой ввод-вывод в этом пакете ЗАПРЕЩЁН (spec §3.4, K3.5), кроме
разбора URL (``urllib.parse`` — чистая функция, без сети) и ``ssl`` в ``tls.py``
(конструирование SSLContext, без запросов).
"""
from .cache_util import ClientCache, cache_key
from .config import Config, config_from_env
from .errors import (
    AuthError,
    BackendError,
    ConfigError,
    McpgError,
    NetworkError,
    NotFoundError,
    SchemaError,
    ToolNotFoundError,
    ToolNotImplementedError,
    to_mcp_content,
    to_mcp_result,
)

__all__ = [
    "Config",
    "config_from_env",
    "ClientCache",
    "cache_key",
    "McpgError",
    "ConfigError",
    "AuthError",
    "NotFoundError",
    "ToolNotFoundError",
    "ToolNotImplementedError",
    "SchemaError",
    "BackendError",
    "NetworkError",
    "to_mcp_result",
    "to_mcp_content",
]
