#!/usr/bin/env python3
"""public_hygiene.py — лёгкая публичная проверка гигиены репозитория (без внутренних списков).

Проверяет только нейтральные категории:
  - приватные IPv4 (10/8, 172.16-31/12, 192.168/16);
  - локальные абсолютные пути (домашние каталоги, служебные корни);
  - секреты и ключи (токены GitHub, приватные ключи, присваивания паролей/токенов).

Использование: python3 scripts/public_hygiene.py [DIR]   (по умолчанию — корень репозитория)
Код возврата: 0 — чисто; 1 — есть совпадения.
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", "__pycache__", ".github"}
SELF = "scripts/public_hygiene.py"
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".whl", ".so", ".pyc", ".ttf", ".woff", ".woff2"}

# Паттерны собраны из частей, чтобы сам файл не содержал буквальных секретных префиксов/путей.
PATTERNS = [
    ("private_ipv4", re.compile(r"(?<![\d.])(?:" + r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}" + r"|" + r"192\.168\.\d{1,3}\.\d{1,3}" + r"|" + r"172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}" + r")(?![\d.])")),
    ("local_path", re.compile("(" + "|".join("/" + p for p in ("root/", "home/", "srv/", "opt/", "mnt/", "var/" + "log/")) + ")")),
    ("secret_prefix", re.compile("(" + "|".join(("gh" + "p_", "gh" + "o_", "github_" + "pat_", "PRIVATE" + " KEY", "PRIVATE" + " KEY BLOCK")) + ")")),
    ("secret_assign", re.compile(r"(?i)['\"]?(?:api[_-]?key|password|secret|token|passwd)['\"]?\s*[=:]\s*['\"][A-Za-z0-9_\-]{16,}['\"]")),
]

# Единственное исключение — тестовая фикстура продукта (не секрет).
ALLOW = {"SECRET-TOKEN-123456"}

def scan(root):
    hits = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            if rel == SELF:
                continue
            if os.path.splitext(fn)[1].lower() in BINARY_EXT:
                continue
            try:
                with open(path, encoding="utf-8", errors="ignore") as f:
                    lines = f.read().splitlines()
            except OSError:
                continue
            for i, line in enumerate(lines, 1):
                for name, rx in PATTERNS:
                    m = rx.search(line)
                    if m:
                        hit = m.group(0)
                        if any(a in line for a in ALLOW):
                            continue
                        if name == "secret_assign":
                            hit = hit.split("=")[0].split(":")[0] + "=***"
                        hits.append((rel, i, name, hit[:80]))
    return hits

def main():
    root = sys.argv[1] if len(sys.argv) > 1 else ROOT
    hits = scan(root)
    if hits:
        print(f"public_hygiene: FAIL — {len(hits)} совпадений")
        for rel, i, name, hit in hits[:100]:
            print(f"  {rel}:{i}: [{name}] {hit}")
        return 1
    print("public_hygiene: OK — совпадений 0")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
