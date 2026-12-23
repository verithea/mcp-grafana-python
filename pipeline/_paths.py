"""Определение каталога продукта в раскладке репозитория.

Продукт может лежать в корне репозитория (публичная раскладка) или в отдельном
подкаталоге, где есть ``pyproject.toml`` (раскладка с каталогом продукта).
"""
from __future__ import annotations

import os


def product_dir(root: str) -> str:
    """Вернуть каталог продукта (где лежит ``pyproject.toml``) внутри ``root``."""
    if os.path.isfile(os.path.join(root, "pyproject.toml")):
        return root
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return root
    for name in names:
        p = os.path.join(root, name)
        if os.path.isfile(os.path.join(p, "pyproject.toml")):
            return p
    return root
