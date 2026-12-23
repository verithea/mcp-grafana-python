#!/usr/bin/env python3
"""Извлечение файлов из Markdown-пакета передачи по заголовкам и md5.

Использование:
    python3 verification/extract_package.py <пакет.md> <каталог-назначения> [--strip N]

Пути блоков нормализуются (без ведущих `/` и `..`); при ``--strip N`` срезаются
первые N компонентов пути. Проверяет md5 блока (содержимое) и md5 файла (содержимое + перевод строки),
а также размер. При любом расхождении выходит с кодом 2 и ничего не пишет.

Ключевой момент: пакет содержит блоки с CRLF, поэтому файл читается с
newline="" (без нормализации переводов строк). Чтение с нормализацией даёт
ложное расхождение md5 у tools_registry.csv, layers_map.csv и др.
"""
import argparse
import hashlib
import os
import re
import sys

HEAD_RE = re.compile(r"^## `(.+?)`\r?$")
META_RE = re.compile(r"·\s*(\d+) Б · md5 файла `([0-9a-f]{32})` · md5 блока `([0-9a-f]{32})`")


def target(path, strip=0):
    parts = [p for p in path.replace("\\", "/").split("/") if p and p not in (".", "..")]
    if strip > 0:
        parts = parts[strip:]
    return os.path.join(*parts) if parts else "unnamed"


def parse(text):
    lines = text.split("\n")
    out = []
    i = 0
    while i < len(lines):
        m = HEAD_RE.match(lines[i])
        if not m:
            i += 1
            continue
        path = m.group(1)
        j = i + 1
        while j < len(lines) and lines[j].strip() == "":
            j += 1
        mm = META_RE.search(lines[j]) if j < len(lines) else None
        if not mm:
            raise SystemExit(f"нет метаданных для {path}")
        size, md5_file, md5_block = int(mm.group(1)), mm.group(2), mm.group(3)
        j += 1
        while j < len(lines) and lines[j].strip() == "":
            j += 1
        fence = lines[j].strip()
        n = len(fence) - len(fence.lstrip("`"))
        k = j + 1
        while k < len(lines) and not (lines[k].strip().startswith("`" * n) and lines[k].strip().strip("`") == ""):
            k += 1
        out.append(dict(path=path, size=size, md5_file=md5_file, md5_block=md5_block,
                        content="\n".join(lines[j + 1:k])))
        i = k + 1
    return out


def main():
    ap = argparse.ArgumentParser(description="Извлечение файлов из Markdown-пакета передачи.")
    ap.add_argument("src")
    ap.add_argument("root")
    ap.add_argument("--strip", type=int, default=0, help="срезать первые N компонентов пути")
    a = ap.parse_args()
    src, root, strip = a.src, a.root, a.strip
    raw = open(src, encoding="utf-8", newline="").read()
    files = parse(raw)
    bad = []
    for f in files:
        b = f["content"].encode("utf-8")
        ok_block = hashlib.md5(b).hexdigest() == f["md5_block"]
        variants = {
            "no_nl": (hashlib.md5(b).hexdigest(), len(b)),
            "lf": (hashlib.md5(b + b"\n").hexdigest(), len(b) + 1),
            "crlf": (hashlib.md5(b + b"\r\n").hexdigest(), len(b) + 2),
        }
        hit = [name for name, (h, s) in variants.items() if h == f["md5_file"] and s == f["size"]]
        f["ok"] = ok_block and bool(hit)
        f["variant"] = hit[0] if hit else None
        if not f["ok"]:
            bad.append(f)
    print(f"блоков={len(files)} уникальных={len({target(f['path'], strip) for f in files})} битых={len(bad)}")
    for f in bad:
        print("БИТЫЙ", f["path"])
    if bad:
        return 2
    for f in files:
        full = os.path.join(root, target(f["path"], strip))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        b = f["content"].encode("utf-8")
        if f["variant"] == "lf":
            b += b"\n"
        elif f["variant"] == "crlf":
            b += b"\r\n"
        with open(full, "wb") as fh:
            fh.write(b)
    print("записано", len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
