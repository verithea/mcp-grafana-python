#!/usr/bin/env python3
"""Сверка инвентаря Go-сервера с контрактами порта.

Вход: JSON от `inventory_go.py` (полный набор категорий).
Выход: отчёт (Markdown или JSON): новые инструменты, исчезнувшие, расхождения
схем (кроме orgId — он добавляется динамическим режимом порта), расхождения
read/write-объявлений, размер набора по умолчанию.

Пример:
    python3 pipeline/diff_upstream.py --go /tmp/go_tools_full.json \
        --product . --format md
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from _paths import product_dir  # noqa: E402


def load_ours(product: str) -> dict:
    sys.path.insert(0, os.path.abspath(product))
    from mcpg_spec import loader  # noqa: PLC0415 - путь добавляется выше

    return {c.name: c for c in loader.load_contracts("auto", "dmo")}


def schema_sig(schema: dict) -> tuple[dict, set]:
    props = {k: v.get("type") for k, v in (schema.get("properties") or {}).items() if k != "orgId"}
    return props, set(schema.get("required") or [])


def diff(go_tools: list[dict], ours: dict) -> dict:
    go = {t["name"]: t for t in go_tools}
    new = sorted(set(go) - set(ours))
    removed = sorted(set(ours) - set(go))
    schema_diffs = []
    access_diffs = []
    for name in sorted(set(go) & set(ours)):
        gp, gr = schema_sig(go[name].get("inputSchema") or {})
        op, orq = schema_sig(ours[name].input_schema)
        if gp != op or gr != orq:
            schema_diffs.append({
                "name": name,
                "go_extra": sorted(set(gp) - set(op)),
                "our_extra": sorted(set(op) - set(gp)),
                "go_required_extra": sorted(gr - orq),
                "our_required_extra": sorted(orq - gr),
                "type_changed": {k: [gp[k], op[k]] for k in set(gp) & set(op) if gp[k] != op[k]},
            })
        go_read = go[name].get("readOnly")
        our_read = (ours[name].access == "read")
        if isinstance(go_read, bool) and go_read != our_read:
            access_diffs.append({"name": name, "go_readOnly": go_read, "our_access": ours[name].access})
    return {
        "go_count": len(go),
        "our_count": len(ours),
        "new": new,
        "removed": removed,
        "schema_diffs": schema_diffs,
        "access_diffs": access_diffs,
    }


def render_md(d: dict, tag: str) -> str:
    lines = [f"# Апстрим {tag}: сверка с портом", ""]
    lines += [
        f"- Инструментов в Go (полный набор): **{d['go_count']}**",
        f"- Инструментов в порте (dmo): **{d['our_count']}**",
        f"- Новых в Go: **{len(d['new'])}**, исчезнувших: **{len(d['removed'])}**",
        f"- Расхождений схем: **{len(d['schema_diffs'])}**, read/write: **{len(d['access_diffs'])}**",
        "",
    ]
    if d["new"]:
        lines += ["## Новые инструменты", ""]
        lines += [f"- `{n}`" for n in d["new"]] + [""]
    if d["removed"]:
        lines += ["## Исчезли из Go", ""] + [f"- `{n}`" for n in d["removed"]] + [""]
    if d["schema_diffs"]:
        lines += ["## Расхождения схем", "",
                  "| Инструмент | Поля только в Go | Поля только у нас | Обязательные только в Go | Обязательные только у нас |",
                  "|---|---|---|---|---|"]
        for s in d["schema_diffs"]:
            lines.append("| `{}` | {} | {} | {} | {} |".format(
                s["name"], ", ".join(s["go_extra"]) or "—", ", ".join(s["our_extra"]) or "—",
                ", ".join(s["go_required_extra"]) or "—", ", ".join(s["our_required_extra"]) or "—"))
        lines.append("")
    if d["access_diffs"]:
        lines += ["## Read/write расходятся", ""]
        lines += [f"- `{a['name']}`: Go readOnly={a['go_readOnly']}, у нас {a['our_access']}"
                  for a in d["access_diffs"]] + [""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--go", required=True)
    ap.add_argument("--product", default=product_dir(ROOT))
    ap.add_argument("--tag", default="")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--out")
    a = ap.parse_args()
    doc = json.load(open(a.go, encoding="utf-8"))
    tools = doc["tools"] if isinstance(doc, dict) else doc
    d = diff(tools, load_ours(a.product))
    text = json.dumps(d, ensure_ascii=False, indent=1) if a.format == "json" else render_md(d, a.tag)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"written {a.out}")
    else:
        print(text)
    changes = len(d["new"]) + len(d["removed"]) + len(d["schema_diffs"]) + len(d["access_diffs"])
    return 10 if changes else 0


if __name__ == "__main__":
    sys.exit(main())
