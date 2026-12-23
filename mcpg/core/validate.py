"""Валидация аргументов инструмента по JSON-схеме из SDD (подмножество draft 2020-12).

Поддерживается то, что реально используется в контрактах спецификации:
``type`` (включая список типов и ``["T","null"]``), ``required``, ``enum``,
``properties``, ``additionalProperties``, ``items``, ``minimum``/``maximum``.

Расхождения фиксируются как ``SchemaError`` — без «мягкой» подстановки значений.
"""
from __future__ import annotations

from typing import Any

from .errors import SchemaError

_TYPE_MAP = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "object": dict,
    "array": list,
    "null": type(None),
}


def _check_type(value: Any, expected: str | list[str]) -> bool:
    types = expected if isinstance(expected, list) else [expected]
    for t in types:
        py = _TYPE_MAP.get(t)
        if py is None:
            continue
        if t in ("integer", "number") and isinstance(value, bool):
            continue
        if isinstance(value, py):
            return True
    return False


def validate_args(schema: dict[str, Any], args: Any, *, tool: str = "") -> dict[str, Any]:
    """Проверить аргументы и вернуть их копию; бросить ``SchemaError`` при ошибке."""
    if not isinstance(schema, dict) or not schema:
        return dict(args or {})
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise SchemaError(f"{tool}: аргументы должны быть объектом, получено {type(args).__name__}")
    errors: list[str] = []
    required = schema.get("required") or []
    for name in required:
        if name not in args or args[name] is None:
            errors.append(f"отсутствует обязательное поле {name!r}")
    props = schema.get("properties") or {}
    addl = schema.get("additionalProperties", True)
    for name, value in args.items():
        if name not in props:
            if addl is False:
                errors.append(f"неизвестное поле {name!r} (additionalProperties=false)")
            continue
        if value is None:
            continue
        p = props[name] or {}
        t = p.get("type")
        if t and not _check_type(value, t):
            errors.append(f"поле {name!r}: ожидался тип {t}, получено {type(value).__name__}")
            continue
        if p.get("enum") and value not in p["enum"]:
            errors.append(f"поле {name!r}: значение {value!r} вне enum {p['enum']}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in p and value < p["minimum"]:
                errors.append(f"поле {name!r}: меньше minimum={p['minimum']}")
            if "maximum" in p and value > p["maximum"]:
                errors.append(f"поле {name!r}: больше maximum={p['maximum']}")
        if isinstance(value, list) and p.get("items"):
            item_t = (p["items"] or {}).get("type")
            for i, item in enumerate(value):
                if item_t and not _check_type(item, item_t):
                    errors.append(f"поле {name!r}[{i}]: ожидался тип {item_t}")
        if isinstance(value, dict) and p.get("properties"):
            try:
                validate_args(p, value, tool=f"{tool}.{name}")
            except SchemaError as exc:
                errors.append(str(exc))
    if errors:
        raise SchemaError(f"{tool}: " + "; ".join(errors), detail={"errors": errors})
    return dict(args)
