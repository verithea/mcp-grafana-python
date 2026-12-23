"""Дополнительный реестр модулей доменов, генерируемый ``scripts/gen_tools.py``.

Модули находятся сканированием пакета (``registry._iter_domain_modules``);
этот реестр — машинная проверка полноты генерации (K3.1 вспомогательно).
"""
from __future__ import annotations

from ..tools._generated import DOMAIN_MODULES

__all__ = ["DOMAIN_MODULES"]
