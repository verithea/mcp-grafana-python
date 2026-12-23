"""Обработка ошибок порта: классы ошибок и MCP-конверт ответа.

Ядро Go-версии возвращает ошибки через ``fmt.Errorf``/``errors.New``; MCP-слой
превращает их в текст ответа с признаком ``isError``. Здесь — та же модель,
но с явным классом ошибки и кодом, чтобы матрица ошибок SDD (Э-2, K2.3) могла
сверяться машиной.

Имена/коды в матрице ошибок будут уточнены Ариадной; до этого используется
нейтральный набор (см. ``MatrixEntry``) — не выдумывать коды «из головы».
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class McpgError(Exception):
    """Базовая ошибка продукта."""

    code = "internal_error"
    retryable = False

    def __init__(self, message: str, *, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "detail": self.detail}


class ConfigError(McpgError):
    """Некорректная конфигурация/флаги."""

    code = "config_error"


class AuthError(McpgError):
    """Ошибка аутентификации/авторизации к бэкенду."""

    code = "auth_error"


class NotFoundError(McpgError):
    """Ресурс не найден."""

    code = "not_found"


class ToolNotFoundError(McpgError):
    """Запрошен неизвестный инструмент (нет в SDD)."""

    code = "tool_not_found"


class ToolNotImplementedError(McpgError):
    """Инструмент объявлен по SDD, но обработчик ещё не реализован (каркас)."""

    code = "tool_not_implemented"


class SchemaError(McpgError):
    """Аргументы не соответствуют JSON-схеме инструмента."""

    code = "schema_error"


class BackendError(McpgError):
    """Ошибка бэкенда (Grafana/datasource): статус HTTP и тело."""

    code = "backend_error"

    def __init__(
        self, message: str, *, status: int = 0, detail: dict[str, Any] | None = None
    ) -> None:
        d = dict(detail or {})
        d.setdefault("status", status)
        super().__init__(message, detail=d)
        self.status = status
        self.retryable = status >= 500 or status == 429


class NetworkError(McpgError):
    """Транспортная ошибка (таймаут, обрыв, TLS)."""

    code = "network_error"
    retryable = True


@dataclass(frozen=True)
class MatrixEntry:
    """Строка матрицы ошибок (Э-2): класс ошибки -> текст ответа MCP."""

    cls: str
    code: str
    response_prefix: str


MATRIX: tuple[MatrixEntry, ...] = (
    MatrixEntry("ConfigError", "config_error", "configuration error"),
    MatrixEntry("AuthError", "auth_error", "authentication error"),
    MatrixEntry("NotFoundError", "not_found", "not found"),
    MatrixEntry("ToolNotFoundError", "tool_not_found", "unknown tool"),
    MatrixEntry("ToolNotImplementedError", "tool_not_implemented", "not implemented"),
    MatrixEntry("SchemaError", "schema_error", "invalid arguments"),
    MatrixEntry("BackendError", "backend_error", "backend error"),
    MatrixEntry("NetworkError", "network_error", "network error"),
)


def to_mcp_result(err: McpgError) -> dict[str, Any]:
    """Конверт ошибки MCP-ответа: ``content`` как text + ``isError=True``."""
    row = next((m for m in MATRIX if m.cls == type(err).__name__), None)
    prefix = row.response_prefix if row else "error"
    return {
        "content": [{"type": "text", "text": f"{prefix}: {err.message}"}],
        "isError": True,
    }


def to_mcp_content(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": False}
