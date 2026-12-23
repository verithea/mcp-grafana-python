"""mcpg — Python-порт MCP-сервера Grafana, сгенерированный по машинночитаемым контрактам спецификации.

Слои пакета:
    core/      конфигурация, CLI-флаги, auth, orgid, TLS, redirect-guard, url-validate,
               кэш клиентов, обработка ошибок (сети здесь нет)
    clients/   HTTP-клиенты бэкендов — ЕДИНСТВЕННОЕ место сетевого ввода-вывода
    tools/     декларативный реестр инструментов + модули доменов (генерируются из SDD)
    testing/   утилиты для тестов (фабрики, моки, валидация схем)
    mcpg_spec  машиночитаемые контракты SDD (пакет рядом с пакетом mcpg)

Инварианты (spec §3.4, K3.5):
    * имена и схемы инструментов берутся ТОЛЬКО из ``mcpg_spec``;
    * сетевой I/O — только в ``clients/`` (проверка — ``scripts/selftest_product.py``).

Особенность порта: в домене инструментов SDD есть модуль ``config``
(``mcpg/tools/config.py``) — поэтому в пакете ``mcpg`` не делается
``from mcpg import <имя>``/``from mcpg import config``; пути импорта всегда
явные (``mcpg.core.config``, ``mcpg.tools.config``).
"""

__version__ = "0.2.0"
SDD_VERSION = "1.0"

__all__ = ["__version__", "SDD_VERSION"]
