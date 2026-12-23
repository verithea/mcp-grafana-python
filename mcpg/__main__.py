"""Точка входа: ``python3 -m mcpg`` (команды каркаса + MCP-сервер по stdio).

    python3 -m mcpg --list-tools         # 119 имён из mcpg_spec
    python3 -m mcpg --list-tools --json  # машиночитаемый список
    python3 -m mcpg --describe <tool>    # JSON-схема инструмента из SDD
    python3 -m mcpg --spec-info          # провенанс контрактов
    python3 -m mcpg --show-config        # конфигурация (секреты маскированы)
    python3 -m mcpg --serve              # MCP-сервер по stdio (JSON-RPC)
"""
from __future__ import annotations

import json
import sys
from typing import Any

import mcpg_spec

from .core.errors import McpgError
from .core.flags import CoreFlags


def _emit(obj: Any) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    flags = CoreFlags.parse(argv)
    ns = flags.argv

    if ns.list_tools:
        from .tools.registry import default_registry

        cfg = flags.to_config()
        reg = default_registry(None if cfg.profile == "dmo" else cfg.profile)
        names = reg.names()
        if ns.limit:
            names = names[: ns.limit]
        if ns.json:
            _emit(names)
        else:
            sys.stdout.write("\n".join(names) + ("\n" if names else ""))
        return 0

    if ns.describe:
        from .tools.registry import default_registry

        _cfg = flags.to_config()
        try:
            _emit(default_registry(None if _cfg.profile == "dmo" else _cfg.profile)
                  .describe(ns.describe))
        except McpgError as err:
            sys.stderr.write(err.message + "\n")
            return 2
        return 0

    if ns.spec_info:
        _emit(mcpg_spec.spec_origin())
        return 0

    if ns.show_config:
        _emit(flags.to_config().masked())
        return 0

    if ns.serve:
        from .server import McpServer

        return McpServer(flags.to_config()).serve()

    sys.stderr.write(
        "укажите команду: --list-tools | --describe <tool> | --spec-info | "
        "--show-config | --serve\n"
    )
    return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
