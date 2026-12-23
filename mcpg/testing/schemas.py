"""Проверки контрактов для тестов: целостность, сверка имён, валидация аргументов."""
from __future__ import annotations

import csv
import os
from typing import Any, Iterable

import mcpg_spec
from ..core.errors import SchemaError
from ..core.validate import validate_args


def diff_tool_names(expected: Iterable[str], actual: Iterable[str]) -> dict[str, list[str]]:
    """Симметричная разница множеств имён (для K3.1/P-3)."""
    e, a = set(expected), set(actual)
    return {"missing": sorted(e - a), "extra": sorted(a - e)}


def parse_registry_names(path: str) -> list[str]:
    """Имена из ``tools_registry.csv`` (эталон SDD)."""
    with open(path, encoding="utf-8", newline="") as f:
        return [row["tool"] for row in csv.DictReader(f, delimiter=";")]


def validate_args_against_spec(schema: dict[str, Any], args: dict[str, Any]) -> None:
    validate_args(schema, args, tool="<test>")


def check_all_contracts() -> list[str]:
    """Проверить контракты: имя, схема-объект, required ⊆ properties.

    Возвращает список проблем (пустой — всё корректно).
    """
    problems: list[str] = []
    for c in mcpg_spec.load_contracts():
        if not c.name or " " in c.name:
            problems.append(f"некорректное имя: {c.name!r}")
        if c.input_schema.get("type") != "object":
            problems.append(f"{c.name}: inputSchema.type != object")
        req = set(c.required)
        props = set(c.properties)
        if not req <= props:
            problems.append(f"{c.name}: required вне properties: {sorted(req - props)}")
        try:
            validate_args(c.input_schema, {}, tool=c.name)
        except SchemaError:
            pass  # ожидаемо для инструментов с обязательными полями
    return problems


def registry_path() -> str:
    _schema, registry, _layers, _label = mcpg_spec.loader._resolve_source("auto")
    return registry
