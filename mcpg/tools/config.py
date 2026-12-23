"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена config (домен Go AddConfigTools, 1 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/config.go`` — генераторы конфигурации агента Alloy
(сейчас один: блок ``loki.process`` с ``stage.label_keep``). Сети нет.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

from typing import Any, Callable

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddConfigTools'
MODULE = 'config'

TOOL_COUNT = 1
GO_LOCATIONS = (
    'tools/config.go' + ':' + '115',
)

DEFAULT_COMPONENT_NAME = "enforce_labels"
DEFAULT_FORWARD_TO = "loki.write.default.receiver"

#: шаблоны нормализации уровня журнала (Go ``stage.replace``, дословно)
LEVEL_REPLACEMENTS = (
    ("^(?i)I(nfo)?$", "info"),
    ("^(?i)W(arn(ing)?)?$", "warn"),
    ("^(?i)E(rr(or)?)?$", "error"),
    ("^(?i)D(ebug)?$", "debug"),
)


def go_quote(text: str) -> str:
    """``%q`` Go для строки: двойные кавычки с экранированием."""
    out = ['"']
    for ch in text:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def suggest_loki_alloy_label_config(args: dict[str, Any]) -> dict[str, Any]:
    """Порт ``suggestLokiAlloyLabelConfig``: сниппет + заметки."""
    approved_labels = [str(x) for x in (args.get("approvedLabels") or [])]
    required_labels = [str(x) for x in (args.get("requiredLabels") or [])]
    if not approved_labels:
        raise _util.ToolError("approvedLabels must contain at least one label")
    component = str(args.get("componentName") or DEFAULT_COMPONENT_NAME)
    forward_to = str(args.get("forwardTo") or DEFAULT_FORWARD_TO)

    # объединение approved и required: иначе required-лейбл получил бы заглушку
    # "unknown" и тут же был бы отброшен stage.label_keep
    approved = sorted(set(approved_labels) | set(required_labels))

    b: list[str] = []
    b.append(f"loki.process {go_quote(component)} {{\n")
    b.append(f"  forward_to = [{forward_to}]\n\n")

    if args.get("normalizeLogLevel"):
        b.append("  // Normalize log level: I/Info/INFO -> info, etc. Patterns are anchored so partial matches\n")
        b.append('  // inside other level values (e.g. "CRITICAL", "trace") aren\'t mangled.\n')
        for expression, replace in LEVEL_REPLACEMENTS:
            b.append("  stage.replace {\n    source = \"level\"\n"
                     f"    expression = {go_quote(expression)}\n"
                     f"    replace = {go_quote(replace)}\n  }}\n")
        b.append("  stage.labels {\n    values = { level = \"\" }\n  }\n\n")

    for name in required_labels:
        b.append(f"  // Soft enforcement: inject \"unknown\" when {go_quote(name)} "
                 f"is missing so violations are queryable.\n")
        b.append("  stage.template {\n"
                 f"    source = {go_quote(name)}\n"
                 "    template = \"{{ if .Value }}{{ .Value }}{{ else }}unknown{{ end }}\"\n  }\n")
        b.append(f"  stage.labels {{\n    values = {{ {name} = \"\" }}\n  }}\n\n")

    b.append("  // Final enforcement: keep only the approved label set.\n")
    b.append("  stage.label_keep {\n    values = [")
    b.append(", ".join(go_quote(label) for label in approved))
    b.append("]\n  }\n")
    b.append("}\n")

    notes = ["stage.label_keep is the last enforcement step — anything not listed "
             "in approvedLabels (or requiredLabels) is dropped."]
    if not args.get("normalizeLogLevel"):
        notes.append("Consider enabling normalizeLogLevel if level values arrive in mixed casing.")
    if required_labels:
        notes.append("Soft enforcement is a runway to hard enforcement; once `unknown` "
                     "counts trend to zero, switch to dropping signals with missing "
                     "required labels.")
    return {"alloy": "".join(b), "notes": notes}


def suggest_loki_alloy_label_config_handler(args: dict[str, Any],
                                            ctx: ToolContext) -> dict[str, Any]:
    return _util.ok(suggest_loki_alloy_label_config(args), args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "suggestLokiAlloyLabelConfig": suggest_loki_alloy_label_config_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
