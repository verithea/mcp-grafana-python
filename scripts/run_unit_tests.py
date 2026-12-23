#!/usr/bin/env python3
"""Запуск офлайн-юнит-тестов mcpg (stdlib unittest, без сети и pytest).

Использование:
    python3 scripts/run_unit_tests.py [--pattern "test_*.py"] [-v]

Код возврата: 0 — все тесты прошли; 1 — есть падения/ошибки.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
PRODUCT = os.path.dirname(_HERE)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pattern", default="test_*.py",
                        help="шаблон файлов тестов (по умолчанию test_*.py)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="подробный вывод unittest")
    args = parser.parse_args(argv)
    cmd = [sys.executable, "-m", "unittest", "discover",
           "-s", "mcpg/tests", "-p", args.pattern, "-t", "."]
    if args.verbose:
        cmd.append("-v")
    return subprocess.run(cmd, cwd=PRODUCT).returncode


if __name__ == "__main__":
    sys.exit(main())
