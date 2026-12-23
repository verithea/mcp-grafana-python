"""Фабрики для тестов: конфигурация, контекст, примеры аргументов по схеме SDD."""
from __future__ import annotations

from typing import Any

from ..core.config import Config
from ..core.context import ToolContext
from mcpg_spec import Contract


def make_config(**kw: Any) -> Config:
    base: dict[str, Any] = {
        "url": "http://grafana.test:3000",
        "api_key": "test-token",
        "org_id": 1,
        "request_timeout_s": 1.0,
    }
    base.update(kw)
    return Config(**base)


def make_context(**kw: Any) -> ToolContext:
    return ToolContext(cfg=make_config(**{k: v for k, v in kw.items() if k != "org_id"}),
                       org_id=kw.get("org_id", 1))


def sample_args(contract: Contract) -> dict[str, Any]:
    """Минимальные валидные аргументы по схеме контракта (для smoke-тестов)."""
    out: dict[str, Any] = {}
    props = contract.properties
    for name in contract.required:
        out[name] = _sample_value(props.get(name) or {})
    return out


def _sample_value(schema: dict[str, Any]) -> Any:
    if schema.get("enum"):
        return schema["enum"][0]
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "string")
    return {
        "string": "x",
        "integer": 1,
        "number": 1.0,
        "boolean": True,
        "array": [],
        "object": {},
    }.get(t, "x")
