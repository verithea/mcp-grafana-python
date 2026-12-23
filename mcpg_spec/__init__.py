"""mcpg_spec — машиночитаемые контракты SDD, привязанные к коду (порт SDD).

Единственный источник имён инструментов, схем аргументов и провенанса.
Никакого хардкода списков инструментов в коде продукта быть не должно:
все инструменты читаются отсюда.

Источник данных (по умолчанию):
    mcpg_spec/snapshot/contracts_schema.json
    mcpg_spec/snapshot/tools_registry.csv

Снапшот контрактов (``mcpg_spec/snapshot/``) входит в поставку — продукт работает
без доступа к внешнему источнику. Живой источник можно задать переменной окружения
``MCPG_SPEC_SOURCE_DIR`` (приоритет загрузки: ``snapshot/``, иначе — он).

Общедоступный API:
    load_contracts(source="auto")   -> list[Contract]
    by_name()                       -> dict[str, Contract]
    names()                         -> list[str]     (в порядке SDD)
    spec_origin()                   -> dict          (откуда прочитано, md5, счётчики)
"""
from __future__ import annotations

from .loader import Contract, by_name, load_contracts, names, spec_origin

__all__ = ["Contract", "load_contracts", "by_name", "names", "spec_origin"]
