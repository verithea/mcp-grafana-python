#!/usr/bin/env python3
"""Самотест конвейера: синтетический инвентарь и ожидаемые расхождения.

Запуск: python3 pipeline/tests/test_diff.py
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIPELINE = os.path.dirname(HERE)
ROOT = os.path.dirname(PIPELINE)
sys.path.insert(0, PIPELINE)
from _paths import product_dir  # noqa: E402

PRODUCT = product_dir(ROOT)


def run(go_doc: dict) -> tuple[int, dict]:
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(go_doc, tmp, ensure_ascii=False)
    tmp.close()
    p = subprocess.run([sys.executable, os.path.join(PIPELINE, "diff_upstream.py"),
                        "--go", tmp.name, "--product", PRODUCT,
                        "--format", "json"], capture_output=True, text=True)
    os.unlink(tmp.name)
    return p.returncode, json.loads(p.stdout) if p.stdout else {}


def main() -> int:
    # 1. Точная копия одного инструмента порта: расхождений быть не должно.
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "inv", os.path.join(PIPELINE, "inventory_go.py"))
    inv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(inv)
    # Без бинарника: берём контракты порта и делаем из них «Go-инструменты».
    sys.path.insert(0, PRODUCT)
    from mcpg_spec import loader
    contracts = loader.load_contracts("auto", "dmo")
    clean = {"tools": [{"name": c.name, "readOnly": c.access == "read",
                        "inputSchema": c.input_schema} for c in contracts]}
    rc, d = run(clean)
    assert rc == 0, f"ожидался rc=0, получен {rc}: {d}"
    assert not d["new"] and not d["schema_diffs"], d

    # 2. Лишний инструмент и лишнее поле: должны быть найдены.
    mutated = json.loads(json.dumps(clean))
    mutated["tools"][0]["inputSchema"].setdefault("properties", {})["newField"] = {"type": "string"}
    mutated["tools"].append({"name": "brand_new_tool", "readOnly": True, "inputSchema": {}})
    rc, d = run(mutated)
    assert rc == 10, f"ожидался rc=10, получен {rc}"
    assert d["new"] == ["brand_new_tool"], d
    assert d["schema_diffs"][0]["go_extra"] == ["newField"], d
    print("pipeline self-test: OK (чистая копия — 0 расхождений; мутация — 2 находки)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
