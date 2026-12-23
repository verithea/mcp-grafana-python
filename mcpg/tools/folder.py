"""Домен SDD ``folder`` (1 инструмент) — порт Go ``tools/folder.go``.

Карта Go-источников (тег ``v2.0.2``): ``tools/folder.go`` — ``createFolder``
(``POST /api/folders`` с ``{title, uid?, parentUid?}``), ответ — модель папки
``models.Folder`` (``id``, ``uid``, ``title``, ``url``, ``hasAcl``, ...) — она
возвращается как есть, без пересборки полей.

Правила паритета (сверено по исходнику Go):

    * ``title`` обязателен; проверка — ДО любого сетевого вызова, текст ошибки
      Go дословно: ``title is required``;
    * ``uid`` и ``parentUid`` добавляются в тело только если заданы — пустая
      строка не передаётся (иначе Grafana сгенерировал бы конфликтующий UID);
    * не-2xx → ``BackendError`` с текстом ``create folder '<title>': ...`` и
      HTTP-статусом (``_util.backend_error``), тело ответа усечено до 1 024 Б;
    * org: заголовок ``X-Grafana-Org-Id`` ставится транспортом из аргумента
      ``orgId`` (динамический режим) или из статического ``org_id``;
    * ответ — MCP-конверт ``content[0].text`` с JSON (``ToolResult.to_mcp``).

Отличия от Go, осознанные: ошибка сетевого слоя приходит как ``NetworkError``
порта (в Go — обёрнутая ошибка клиента OpenAPI); текст остаётся префиксным
``create folder '<title>': ...``, чтобы вызывающая сторона видела, какой вызов
не удался.

Имя инструмента в коде не дублируется: привязка к контракту — по имени
Go-обработчика (``HANDLERS``, ``contract.go_handler``, тест S-9), поэтому
переименование MCP-инструмента в SDD не требует правки этого модуля.
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.context import ToolContext
from . import _util
from ._util import ToolError

MODULE = "folder"


def build_folder_body(args: dict[str, Any]) -> dict[str, Any]:
    """Тело ``CreateFolderCommand``: обязательный ``title`` + непустые ``uid``/``parentUid``."""
    title = str(args.get("title") or "")
    if not title:
        raise ToolError("title is required")
    body: dict[str, Any] = {"title": title}
    uid = str(args.get("uid") or "")
    if uid:
        body["uid"] = uid
    parent_uid = str(args.get("parentUid") or "")
    if parent_uid:
        body["parentUid"] = parent_uid
    return body


def create_folder_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``create_folder``: ``POST /api/folders`` → модель созданной папки."""
    body = build_folder_body(args)
    resp = _util.grafana_request(ctx, "POST", "/api/folders", json_payload=body,
                                 args=args, what=f"create folder '{body['title']}'")
    data = _util.json_body(resp)
    if not isinstance(data, dict):
        raise ToolError("create folder: ожидался JSON-объект папки")
    return _util.ok(data, args).to_mcp()


#: ключ привязки — имя Go-обработчика из контракта SDD (не имя инструмента)
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "createFolder": create_folder_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструмент домена (реализация — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
