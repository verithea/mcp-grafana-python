"""Core panel для save_chart: порт Go tools/save_chart_core.go (упрощённо)."""
from __future__ import annotations

import copy
import json
from functools import lru_cache
from importlib import resources
from typing import Any

CORE_PANEL = "core-panels.json"
CONSTANTS = "constants.json"
CHART_OPTIONS = "chart-options.json"


class ChartError(ValueError):
    """График нельзя сохранить в core panel."""


@lru_cache(maxsize=1)
def _registry() -> dict[str, Any]:
    raw = resources.files("mcpg").joinpath("data", "viz", CORE_PANEL).read_text(encoding="utf-8")
    return json.loads(raw)


@lru_cache(maxsize=1)
def _constants() -> dict[str, Any]:
    raw = resources.files("mcpg").joinpath("data", "viz", CONSTANTS).read_text(encoding="utf-8")
    return json.loads(raw)


@lru_cache(maxsize=1)
def _chart_options() -> dict[str, Any]:
    raw = resources.files("mcpg").joinpath("data", CHART_OPTIONS).read_text(encoding="utf-8")
    return json.loads(raw)


def core_version() -> str:
    """Минимальная версия Grafana для сохранённой панели (constants.coreVersion)."""
    value = (_constants().get("coreVersion") or {}).get("value")
    if not isinstance(value, str):
        raise ChartError("constants.json: coreVersion is missing")
    return value


def _row(chart_type: str) -> dict[str, Any]:
    for row in _registry().get("charts") or []:
        if row.get("chart") == chart_type:
            return row
    raise ChartError(f"unknown chart type: {chart_type}")


def _entries(chart_type: str, section: str) -> list[dict[str, Any]]:
    chart = (_chart_options().get("charts") or {}).get(chart_type) or {}
    return list(chart.get(section) or [])


def _set_path(root: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    node = root
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


def _core_place(entry: dict[str, Any] | None,
                row: dict[str, Any] | None = None) -> tuple[str, str] | None:
    core = (entry or {}).get("core")
    if isinstance(core, dict) and core.get("root") and core.get("path"):
        return str(core["root"]), str(core["path"])
    path = (entry or {}).get("path")
    if row is not None and path in (row.get("fieldOptions") or []):
        return "fieldConfig", str(path)
    return None


def core_panel(chart: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Собрать core panel графика. Возвращает ``(panel, dropped)``."""
    chart_type = str(chart.get("type") or "")
    if not chart_type:
        raise ChartError("chart type is required")
    row = _row(chart_type)
    if row.get("panel") in (None, "", "none"):
        raise ChartError(f"{chart_type} has no core Grafana panel")
    options_root = copy.deepcopy(row.get("options") or {})
    field_root: dict[str, Any] = {}
    chart_options = chart.get("options") if isinstance(chart.get("options"), dict) else {}
    field_config = chart.get("fieldConfig") if isinstance(chart.get("fieldConfig"), dict) else {}
    field_defaults = field_config.get("defaults") if isinstance(field_config.get("defaults"), dict) else {}
    unit = chart.get("unit")
    if unit:
        field_root["unit"] = unit
    for key, value in field_defaults.items():
        field_root[key] = copy.deepcopy(value)
    dropped: list[str] = []
    for section, provided, root, is_field in (
        ("options", chart_options, options_root, False),
        ("fieldConfig", field_defaults, field_root, True),
    ):
        entries = {e.get("path"): e for e in _entries(chart_type, section)}
        for entry in entries.values():
            place = _core_place(entry, row)
            if place and entry.get("path") not in provided and "default" in entry:
                _set_path(root if place[0] == "options" else field_root,
                          place[1], copy.deepcopy(entry["default"]))
        for path, value in provided.items():
            place = _core_place(entries.get(path), row)
            if place:
                target = options_root if place[0] == "options" else field_root
                _set_path(target, place[1], copy.deepcopy(value))
            else:
                dropped.append(("" if is_field else "options.") + str(path))
    overrides: list[dict[str, Any]] = []
    field_entries = {e.get("path"): e for e in _entries(chart_type, "fieldConfig")}
    for override in field_config.get("overrides") or []:
        if not isinstance(override, dict):
            continue
        carried = []
        for prop in override.get("properties") or []:
            if not isinstance(prop, dict):
                continue
            pid = str(prop.get("id") or "")
            place = _core_place(field_entries.get(pid), row)
            if place and place[0] == "fieldConfig":
                carried.append({"id": place[1], "value": prop.get("value")})
            else:
                dropped.append(f"fieldConfig.overrides.{pid}")
        if carried:
            overrides.append({"matcher": override.get("matcher"), "properties": carried})
    panel: dict[str, Any] = {
        "type": row["panel"], "pluginVersion": core_version(),
        "options": options_root,
        "fieldConfig": {"defaults": field_root, "overrides": overrides},
    }
    title = chart.get("title")
    if isinstance(title, str) and title.strip():
        panel["title"] = title
    return panel, sorted(set(dropped))
