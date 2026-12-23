#!/usr/bin/env python3
"""Генератор каркаса инструментов (этап 3 конвейера контрактов).

Вход  (SDD, только чтение): контракты через ``mcpg_spec`` (снимок ``snapshot/`` или
источник, заданный переменной окружения ``MCPG_SPEC_SOURCE_DIR``).
Выход (только внутри каталога продукта):
    mcpg_spec/snapshot/contracts_schema.json, tools_registry.csv, layers_map.csv, MANIFEST.json
    mcpg/tools/<модуль>.py  — по одному модулю на домен; объявление инструментов
                              (имя -> контракт SDD по имени) + заглушка обработчика
    mcpg/tools/_generated.py — реестр сгенерированных модулей (не литералы инструментов)
    mcpg/tools/_manifest.json — манифест генерации (домены, модули, md5 входов)

Идемпотентность: файлы пишутся только при изменении содержимого; повторный
прогон даёт 0 изменений (P-2).

Guard З-1 (2026-10-20): модуль домена, который **не является каркасом**
(нет маркера ``register_stub`` или размер ≥ ``IMPL_MIN_BYTES``), не перезаписывается
— ни молча, ни по ``continue``: прогон **отказывает** (``ImplementedOverwriteRefused``,
ненулевой код возврата, все неперезаписанные модули в сообщении). Перезапись
реализованного модуля возможна только явным ``--force-overwrite-implemented``.
Прецедент: инцидент 15:34:14 — stage 3 затёр 36 реализованных модулей каркасом.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
PRODUCT = os.path.dirname(_HERE)  # каталог продукта
if PRODUCT not in sys.path:
    sys.path.insert(0, PRODUCT)

import mcpg_spec  # noqa: E402
from mcpg_spec import loader  # noqa: E402

TOOLS_DIR = os.path.join(PRODUCT, "mcpg", "tools")
SNAPSHOT = mcpg_spec.loader.SNAPSHOT_DIR
# Признак каркаса (З-1): маркер register_stub + размер меньше порога реализации.
# Порог согласован с mcpg/tools/expected_implemented.json ("min_implemented_bytes": 2500).
STUB_MARKER = "register_stub"
IMPL_MIN_BYTES = 2500
HEADER = '"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.\n'
HEADER += "\nМодуль домена {module} (домен Go {domain}, {n} инструментов).\n"
HEADER += "Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.\n"
HEADER += '"""\n'
# Страховка от конфликта имён: домен ``config`` (mcpg/tools/config.py) не должен
# перекрывать адрес ``mcpg.core.config`` при неаккуратных импортах.
GUARD = (
    "# страховка от конфликта имён: домен config не перекрывает mcpg.core.config\n"
    "import importlib as _importlib\n"
    "_importlib.import_module('mcpg.core.config')\n\n"
)


def _md5_file(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_if_changed(path: str, text: str) -> bool:
    """Записать файл, только если содержимое отличается. True — файл изменён."""
    data = text.encode("utf-8")
    if os.path.exists(path):
        with open(path, "rb") as f:
            if f.read() == data:
                return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return True


class ImplementedOverwriteRefused(RuntimeError):
    """Отказ guard З-1: прогон попытался перезаписать реализованный модуль домена.

    ``modules`` — список пар (имя модуля, причина: размер и наличие маркера).
    Молчаливое ``continue`` и тихая перезапись запрещены (инцидент 15:34:14).
    """

    def __init__(self, modules: list[tuple[str, str]]) -> None:
        self.modules = list(modules)
        detail = "; ".join(f"модуль {name} реализован ({reason}) — перезапись запрещена"
                           for name, reason in self.modules)
        super().__init__(
            "отказ: " + detail
            + " | осознанная перезапись — только с флагом --force-overwrite-implemented")


def classify_module(path: str) -> str:
    """Класс модуля домена: ``missing`` | ``stub`` | ``implemented`` | ``handwritten``.

    * ``missing``     — файла нет (перезапись допустима, создаём каркас);
    * ``stub``        — каркас: есть маркер ``register_stub`` И размер < IMPL_MIN_BYTES;
    * ``implemented`` — не каркас: маркера ``register_stub`` нет ИЛИ размер ≥ IMPL_MIN_BYTES
                        (перезапись запрещена без ``--force-overwrite-implemented``);
    * ``handwritten`` — файл без шапки ``СГЕНЕРИРОВАНО`` (рукописный, не наш).
    """
    if not os.path.exists(path):
        return "missing"
    size = os.path.getsize(path)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return "implemented"
    if "СГЕНЕРИРОВАНО" not in text:
        return "handwritten"
    if STUB_MARKER in text and size < IMPL_MIN_BYTES:
        return "stub"
    return "implemented"


def _implemented_reason(path: str) -> str:
    """Текст причины отказа для реализованного модуля (размер + маркер)."""
    size = os.path.getsize(path) if os.path.exists(path) else -1
    try:
        with open(path, encoding="utf-8") as f:
            has_marker = STUB_MARKER in f.read()
    except OSError:
        has_marker = False
    if size >= 0 and not has_marker:
        return f"{size} Б, маркер {STUB_MARKER} отсутствует"
    if size >= 0 and has_marker:
        return f"{size} Б, маркер {STUB_MARKER} есть, но размер ≥ порога {IMPL_MIN_BYTES} Б"
    return "не читается"


def _is_stub_module(path: str) -> bool:
    """Модуль домена — чистый каркас (сохраняет прежний смысл для сирот)."""
    return classify_module(path) in ("missing", "stub")


def _render_module(module: str, domain: str, tools: list[mcpg_spec.Contract]) -> str:
    lines = [HEADER.format(module=module, domain=domain, n=len(tools))]
    lines.append("from __future__ import annotations\n\n")
    lines.append(GUARD)
    lines.append("from typing import Any\n\n")
    lines.append("from .registry import ToolRegistry\n\n")
    lines.append(f"DOMAIN_GO = {domain!r}\n")
    lines.append(f"MODULE = {module!r}\n\n")
    lines.append("TOOL_COUNT = " + str(len(tools)) + "\n")
    # Без подписи типа: ``tuple[str, ...]`` вычисляется на этапе выполнения и падает
    # под Python 3.8 (PEP 585 недоступен), а штатный pytest-контур продукта — 3.8.
    lines.append("GO_LOCATIONS = (\n")
    for c in tools:
        lines.append(f"    {c.go_file!r} + ':' + {c.line!r},\n")
    lines.append(")\n\n\n")
    lines.append("def register(registry: ToolRegistry, module_name: str = __name__) -> None:\n")
    lines.append('    """Зарегистрировать все инструменты домена (обработчики — заглушки).\n\n')
    lines.append("    Имена инструментов НЕ дублируются в коде: они читаются из контрактов\n")
    lines.append("    SDD (``mcpg_spec``) — здесь только порядок файлов Go для сверки.\n")
    lines.append('    """\n')
    lines.append("    for contract in registry.contracts_of_module(MODULE):\n")
    lines.append("        registry.register_stub(contract.name, module_name)\n\n\n")
    lines.append("def handlers_for(name: str) -> Any:\n")
    lines.append('    """Точка расширения: обработчик конкретного инструмента (В2/Дедал)."""\n')
    lines.append("    return None\n")
    return "".join(lines)


def _render_index(modules: dict[str, str]) -> str:
    lines = [
        '"""СГЕНЕРИРОВАНО: реестр модулей доменов (scripts/gen_tools.py). Не редактировать.\n',
        "\nСлужебный модуль: хранит только имена модулей-доменов, не имена инструментов.\n",
        '"""\n',
        # Без подписи типа: ``tuple[str, ...]`` вычисляется на этапе выполнения и падает
        # под Python 3.8 (PEP 585 недоступен), а штатный pytest-контур продукта — 3.8.
        "from __future__ import annotations\n\n",
        "DOMAIN_MODULES = (\n",
    ]
    for mod in sorted(modules):
        lines.append(f"    {mod!r},\n")
    lines.append(")\n")
    return "".join(lines)


def snapshot_inputs() -> list[str]:
    """Скопировать входные артефакты SDD в mcpg_spec/snapshot (при изменении).

    Ред. 3 (З-3, 2026-10-21): адрес снимка читается из ``loader.SNAPSHOT_DIR``
    В МОМЕНТ вызова, а не из модульной константы ``SNAPSHOT``, снятой при импорте.
    Дефект (M-GT-1, пойман мутационным зондом 21.10): константа не следовала за
    подменой ``loader.SNAPSHOT_DIR``, и запись уходила в боевой
    ``mcpg_spec/snapshot/`` мимо песочницы теста S-4d. ``SNAPSHOT`` оставлен
    значением по умолчанию (совместимость), приоритет — у атрибута загрузчика.
    """
    changed: list[str] = []
    dir_current = getattr(loader, "SNAPSHOT_DIR", None) or SNAPSHOT
    pairs = [
        (loader.REL_SCHEMA, os.path.join(dir_current, "contracts_schema.json")),
        (loader.REL_REGISTRY, os.path.join(dir_current, "tools_registry.csv")),
        (loader.REL_LAYERS, os.path.join(dir_current, "layers_map.csv")),
    ]
    os.makedirs(dir_current, exist_ok=True)
    for rel, dst in pairs:
        src = os.path.join(loader.SOURCE_DIR, rel) if loader.SOURCE_DIR else ""
        if not src or not os.path.exists(src):
            continue
        if os.path.exists(dst) and _md5_file(src) == _md5_file(dst):
            continue
        shutil.copyfile(src, dst)
        changed.append(dst)
    # наблюдаемость для теста S-4d: фактические пути записи снимка (в т.ч. пусто)
    globals()["_last_snapshot_paths"] = list(changed)
    return changed


def generate(check_only: bool = False, force_overwrite_implemented: bool = False,
             tools_dir: str | None = None) -> dict[str, object]:
    """Сгенерировать модули доменов и снапшот. Возвращает сводку изменений.

    Guard З-1 проверяется **до первой записи**: если среди модулей доменов есть
    реализованный (не каркас), поднимается ``ImplementedOverwriteRefused`` и на диск
    не пишется ничего. ``--check`` отказывает так же. ``tools_dir`` (по умолчанию
    ``mcpg/tools``) — точка изоляции для теста guard: каталог с «реализованными»
    модулями во временной папке, боевой продукт не трогается.
    """
    tools_dir = tools_dir or TOOLS_DIR
    contracts = mcpg_spec.load_contracts("auto")  # снимок контрактов (или MCPG_SPEC_SOURCE_DIR)
    schema_in, registry_in, _layers_in, spec_source = loader._resolve_source("auto")
    by_module: dict[str, list[mcpg_spec.Contract]] = {}
    for c in contracts:
        by_module.setdefault(c.module, []).append(c)

    # --- Guard З-1: реализованные модули не перезаписываются молча ----------
    implemented: list[tuple[str, str]] = []
    preserved: list[str] = []
    for module in sorted(by_module):
        path = os.path.join(tools_dir, f"{module}.py")
        kind = classify_module(path)
        if kind == "implemented":
            implemented.append((module, _implemented_reason(path)))
        elif kind == "handwritten":
            preserved.append(module)  # рукописный модуль — не наш, не трогаем
    if implemented and not force_overwrite_implemented:
        raise ImplementedOverwriteRefused(implemented)

    changed: list[str] = []
    if not check_only:
        changed.extend(snapshot_inputs())

    modules: dict[str, str] = {}
    for module, tools in sorted(by_module.items()):
        domain = tools[0].domain
        path = os.path.join(tools_dir, f"{module}.py")
        modules[module] = domain
        if module in preserved:
            continue
        # реализованный модуль сюда доходит только по явному --force-overwrite-implemented
        overwriting = any(name == module for name, _ in implemented)
        if not check_only and _write_if_changed(path, _render_module(module, domain, tools)):
            changed.append(path)
            if overwriting:
                print(f"ВНИМАНИЕ: перезаписан реализованный модуль {module} "
                      f"(--force-overwrite-implemented)", file=sys.stderr)

    idx_path = os.path.join(tools_dir, "_generated.py")
    if not check_only and _write_if_changed(idx_path, _render_index(modules)):
        changed.append(idx_path)

    manifest = {
        "generator": "scripts/gen_tools.py",
        "spec_source": spec_source,
        "inputs": {
            "contracts_schema.json": _md5_file(schema_in),
            "tools_registry.csv": _md5_file(registry_in),
        },
        "tools": len(contracts),
        "modules": {
            m: {"domain": d, "tools": [t.name for t in by_module[m]]}
            for m, d in sorted(modules.items())
        },
    }
    man_path = os.path.join(tools_dir, "_manifest.json")
    man_text = json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if not check_only and _write_if_changed(man_path, man_text):
        changed.append(man_path)

    stale = []
    if os.path.isdir(tools_dir):
        expected = {f"{m}.py" for m in modules}
        for fn in os.listdir(tools_dir):
            if fn.endswith(".py") and fn not in expected and fn not in (
                "__init__.py", "registry.py", "_generated.py"
            ) and not check_only and _is_stub_module(os.path.join(tools_dir, fn)):
                # удаляем только каркасные сироты; рукописные/реализованные — не трогаем
                os.remove(os.path.join(tools_dir, fn))
                stale.append(fn)
    return {
        "changed": changed,
        "stale_removed": stale,
        "preserved": preserved,
        "tools": len(contracts),
        "modules": len(modules),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="генератор каркаса mcpg по контрактам SDD")
    ap.add_argument("--check", action="store_true", help="только проверить, без записи")
    ap.add_argument(
        "--force-overwrite-implemented", action="store_true",
        help="ОСОЗНАННО разрешить перезапись реализованных модулей доменов каркасом "
             "(по умолчанию guard З-1 отказывает с кодом 2)")
    ns = ap.parse_args(argv)
    try:
        res = generate(check_only=ns.check,
                       force_overwrite_implemented=ns.force_overwrite_implemented)
    except ImplementedOverwriteRefused as exc:
        print(str(exc), file=sys.stderr)
        print(json.dumps({"refused": [[m, r] for m, r in exc.modules]},
                         ensure_ascii=False, indent=1))
        return 2  # ненулевой код: guard сработал, на диск ничего не записано
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
