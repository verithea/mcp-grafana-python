"""CLI-флаги и разрешение конфигурации из argv — часть ядра (``cmd/mcp-grafana/main.go``).

Транспортные команды (``--list-tools``, ``--describe``, ``--serve``) и параметры
подключения — здесь; конфигурация собирается ``CoreFlags.to_config()``.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from typing import Any

from .config import Config, config_from_env


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python3 -m mcpg",
        description="mcpg — MCP-сервер Grafana (Python port, spec v1.0)",
    )
    p.add_argument("--list-tools", action="store_true", help="напечатать имена инструментов")
    p.add_argument("--describe", metavar="TOOL", help="напечатать JSON-схему инструмента")
    p.add_argument("--serve", action="store_true", help="запустить MCP-сервер (stdio)")
    p.add_argument("--show-config", action="store_true", help="напечатать конфигурацию (секреты маскированы)")
    p.add_argument("--spec-info", action="store_true", help="провенанс загруженных контрактов SDD")
    p.add_argument("--json", action="store_true", help="машинный вывод (JSON) для --list-tools")
    p.add_argument("--limit", type=int, default=0, help="ограничить число строк вывода")
    # параметры подключения (выше env)
    p.add_argument("--grafana-url", dest="url", default=None)
    p.add_argument("--api-key", dest="api_key", default=None)
    p.add_argument("--basic-user", dest="basic_user", default=None)
    p.add_argument("--basic-password", dest="basic_password", default=None)
    p.add_argument("--org-id", dest="org_id", type=int, default=None)
    p.add_argument("--dynamic-multi-org", dest="dynamic_multi_org", action="store_true", default=None)
    p.add_argument("--tls-skip-verify", dest="tls_skip_verify", action="store_true", default=None)
    p.add_argument("--allow-cross-origin-redirects", dest="allow_cross_origin_redirects", action="store_true", default=None)
    p.add_argument("--bearer-token", dest="mcp_bearer_token", default=None)
    p.add_argument("--transport", choices=("stdio", "streamable-http"), default=None)
    # профиль запуска (З-3е, F-2): имя флага и поведение — как в Go main.go
    # (`flag.BoolVar(&dt.write, "disable-write", false, ...)`): read-only режим.
    p.add_argument("--profile", choices=("dmo", "plain", "ro", "default", "default-ro"), default=None,
                   help="профиль запуска: состав инструментов (dmo — канон, ro — read-only)")
    p.add_argument("--disable-write", dest="disable_write", action="store_true", default=None,
                   help="отключить write-инструменты (эквивалент --profile ro)")
    return p


@dataclass
class CoreFlags:
    """Разобранные флаги: транспортные команды + переопределения конфигурации."""

    argv: Any
    overrides: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def parse(cls, argv: list[str] | None = None) -> "CoreFlags":
        ns = build_parser().parse_args(argv)
        overrides = {
            k: v
            for k, v in vars(ns).items()
            if k
            in (
                "url",
                "api_key",
                "basic_user",
                "basic_password",
                "org_id",
                "dynamic_multi_org",
                "tls_skip_verify",
                "allow_cross_origin_redirects",
                "mcp_bearer_token",
                "transport",
                "profile",
            )
            and v is not None
        }
        return cls(argv=ns, overrides=overrides)

    def resolve_profile(self) -> str | None:
        """Профиль запуска из флагов (``--disable-write`` сильнее ``--profile``).

        Возвращает ``None``, если профиль флагами не задан (тогда действует
        ``Config.profile``/env). ``--disable-write`` и ``--profile dmo`` вместе —
        ошибка: Go-флаг write отключает, а ``dmo`` — канон с write.
        """
        flag_profile = getattr(self.argv, "profile", None)
        if getattr(self.argv, "disable_write", False):
            if flag_profile == "default":
                # подмножество default: пересечение с ro-поведением (снимок)
                return "default-ro"
            if flag_profile not in (None, "ro"):
                raise SystemExit(
                    "--disable-write несовместим с --profile %s (write-инструменты "
                    "отключены; используйте --profile ro или default)" % flag_profile)
            return "ro"
        return flag_profile

    def to_config(self, env: dict[str, str] | None = None) -> Config:
        profile = self.resolve_profile()
        if profile is not None:
            self.overrides["profile"] = profile
        return config_from_env(env=env, **self.overrides)
