"""СХЕМЫ ПЛАГИНОВ DATASOURCE: не редактировать вручную (данные, не код).

Источник (тег ``v2.0.2``, read-only): ``_Скрипты_и_логи/_vendor/mcp-grafana/
tools/datasource_schemas/*_schema.json`` — embed-набор Go-версии
(``//go:embed *.json``, пакет ``datasourceschemas``). Перенос — поштучно, без
изменения содержимого: байты файла = байты соответствующего JSON, чтобы
поведение ``create_datasource``/``update_datasource`` (двухшаговый флоу с
guidance по полям) совпадало с Go.

Формат (см. ``tools/datasource_schemas/datasource_schemas_utils.go``):
``{"pluginType", "pluginName", "docURL", "fields": [{id, key, label, description,
valueType, target, section?, required?, defaultValue?, lifecycle?, kind?, tags?,
dependsOn?, validations?, ui?}]}``.

Чтение — ``mcpg.tools._ds_schemas.load(plugin_type)``: имя файла —
``<pluginType>_schema.json``; отсутствие файла = у плагина нет схемы
(``nil, nil`` в Go) → инструмент отвечает no-schema guidance.
"""
from __future__ import annotations

import json
import os
from typing import Any

SCHEMA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datasource_schemas")

#: общие поля, которые Go добавляет к схеме любого плагина
COMMON_FIELDS: tuple[dict[str, Any], ...] = (
    {
        "id": "root.uid", "key": "uid", "label": "UID",
        "description": ("Custom unique identifier for this datasource. "
                        "If omitted, Grafana generates one automatically."),
        "valueType": "string", "target": "root",
    },
    {
        "id": "root.isDefault", "key": "isDefault", "label": "Default datasource",
        "description": ("When true, this datasource is pre-selected for new panels. "
                        "Only one datasource per organization can be the default."),
        "valueType": "boolean", "target": "root", "defaultValue": False,
    },
)

#: поля, которые Go никогда не показывает и не применяет (PII/креды)
EXCLUDED_FIELD_IDS = frozenset({
    "root.basicAuthUser", "root.user", "jsonData.user", "jsonData.username",
})

#: семантические типы кредов: поле, помеченное ``semanticType=password`` (и аналоги),
#: в guidance не попадает независимо от ``target`` — иначе секрет попал бы в ответ LLM.
#: Дополнение к ``EXCLUDED_FIELD_IDS`` (Go перечисляет id точечно; список шире и
#: безопаснее — см. отчёт З-2 пакет 2, раздел расхождений).
SENSITIVE_SEMANTIC_TYPES = frozenset({"password", "secret", "token", "apiKey"})

#: маркеры имени кредового поля (ключ РАВЕН либо заканчивается на маркер):
#: ``password``/``token``/``apiKey``/``secret``. Подстрочный поиск слишком широк:
#: по 63 схемам он выкидывал из guidance ``tokenUri``/``tokenUrl`` (URL, не секреты),
#: ``useManagedSecret``, ``allowCleartextPasswords``, ``authenticateWithToken`` — булевы
#: флаги; проверка «== или суффикс» затрагивает только настоящие поля-креды.
SENSITIVE_KEY_SUFFIXES = ("password", "passwd", "token", "apikey", "secret")


def schema_path(plugin_type: str) -> str:
    """Путь файла схемы плагина (без проверки существования)."""
    return os.path.join(SCHEMA_DIR, f"{plugin_type}_schema.json")


def load(plugin_type: str) -> dict[str, Any] | None:
    """Схема плагина или ``None`` (порт ``LoadDatasourceSchema``: нет файла → nil)."""
    path = schema_path(plugin_type)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"схема {plugin_type}: ожидался объект, получено {type(data).__name__}")
    return data


def known_plugin_types() -> list[str]:
    """Типы плагинов, для которых есть схема (порт ``KnownPluginTypes``)."""
    if not os.path.isdir(SCHEMA_DIR):
        return []
    out = []
    for name in sorted(os.listdir(SCHEMA_DIR)):
        if name.endswith("_schema.json"):
            out.append(name[: -len("_schema.json")])
    return out


def schema_files() -> list[str]:
    """Имена файлов схем (для сверки комплектности с Go-набором)."""
    if not os.path.isdir(SCHEMA_DIR):
        return []
    return sorted(n for n in os.listdir(SCHEMA_DIR) if n.endswith("_schema.json"))
