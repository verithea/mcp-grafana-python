"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена unassigned (домен Go unassigned, 7 инструментов; контрактов v2.10.0 не осталось).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

from typing import Any

from .registry import ToolRegistry

DOMAIN_GO = 'unassigned'
MODULE = 'unassigned'

#: домен-«носитель чужих контрактов»: заглушки здесь ничего не говорят о
#: готовности продукта — контракты привязаны по Go-обработчику в своих доменах
DOMAIN_ROLE = "carrier"

TOOL_COUNT = 7
GO_LOCATIONS = (
    'tools/agento11y_agents.go' + ':' + '297',
    'tools/alerting_routing.go' + ':' + '156',
    'tools/alerting_routing.go' + ':' + '225',
    'tools/alerting_silences.go' + ':' + '416',
    'tools/alerting_silences.go' + ':' + '428',
    'tools/dashboard_versions.go' + ':' + '77',
    'tools/incident_custom_fields.go' + ':' + '92',
)


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать все инструменты домена (обработчики — заглушки).

    Имена инструментов НЕ дублируются в коде: они читаются из контрактов
    SDD (``mcpg_spec``) — здесь только порядок файлов Go для сверки.
    """
    for contract in registry.contracts_of_module(MODULE):
        registry.register_stub(contract.name, module_name)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (В2/Дедал)."""
    return None
