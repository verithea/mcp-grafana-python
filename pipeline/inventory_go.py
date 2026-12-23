#!/usr/bin/env python3
"""Инвентарь инструментов Go-сервера mcp-grafana через stdio MCP.

Запускает бинарник релиза и снимает `tools/list` — это авторитетный список
того, что сервер отдаёт клиенту (а не греп по исходникам).

Пример:
    python3 pipeline/inventory_go.py --binary /tmp/mcp-grafana-2.7.0
    python3 pipeline/inventory_go.py --binary ./mcp-grafana --category prometheus
"""
import argparse
import json
import os
import subprocess
import sys

# Категории из флага --enabled-tools апстрима (2.7.0). Порядок не важен.
CATEGORIES = [
    "admin", "agento11y", "alerting", "annotations", "api", "asserts", "assistant",
    "azuremonitor", "cloudlogging", "cloudwatch", "config", "dashboard", "datasource",
    "dbo11y", "docs", "dsquery", "elasticsearch", "errortracking", "examples", "folder",
    "graphite", "incident", "influxdb", "loki", "navigation", "notebooks", "oncall",
    "plugin", "prometheus", "provisioning", "proxied", "pyroscope", "quickwit",
    "rendering", "runpanelquery", "search", "snapshot", "sql", "tempo", "user", "xray",
]


def inventory(binary: str, categories: list[str] | None, timeout: float = 30.0) -> list[dict]:
    """Снять tools/list у бинарника. categories=None — набор по умолчанию."""
    args = [binary, "--usage-stats=disabled"]
    if categories is not None:
        args += ["--enabled-tools", ",".join(categories)]
    env = dict(os.environ, GRAFANA_URL="http://127.0.0.1:9", DO_NOT_TRACK="1")
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, bufsize=1, env=env)

    def rpc(i, method, params=None):
        req = {"jsonrpc": "2.0", "id": i, "method": method}
        if params is not None:
            req["params"] = params
        p.stdin.write(json.dumps(req) + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())

    try:
        rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "inventory", "version": "0"}})
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        p.stdin.flush()
        tools = rpc(2, "tools/list")["result"]["tools"]
        return [{
            "name": t.get("name"),
            "title": (t.get("annotations") or {}).get("title"),
            "description": t.get("description") or "",
            "readOnly": (t.get("annotations") or {}).get("readOnlyHint"),
            "destructive": (t.get("annotations") or {}).get("destructiveHint"),
            "annotations": dict(t.get("annotations") or {}),
            "inputSchema": t.get("inputSchema") or {},
            "meta": dict(t.get("_meta") or {}),
        } for t in tools]
    finally:
        p.stdin.close()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()


def by_category(binary: str) -> dict[str, list[str]]:
    """Точная карта «категория -> инструменты» по отдельным прогонам."""
    result = {}
    for cat in CATEGORIES:
        try:
            result[cat] = sorted(t["name"] for t in inventory(binary, [cat]))
        except Exception as exc:  # noqa: BLE001 - категория может отсутствовать в версии
            result[cat] = [f"<error: {type(exc).__name__}>"]
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", required=True)
    ap.add_argument("--category", help="одна категория; по умолчанию — полный набор")
    ap.add_argument("--default", action="store_true", help="набор по умолчанию (без --enabled-tools)")
    ap.add_argument("--with-categories", action="store_true", help="добавить карту категорий")
    ap.add_argument("--out")
    a = ap.parse_args()
    cats = [a.category] if a.category else (None if a.default else CATEGORIES)
    tools = inventory(a.binary, cats)
    doc = {"count": len(tools), "categories": cats if cats else "default", "tools": tools}
    if a.with_categories:
        doc["by_category"] = by_category(a.binary)
    text = json.dumps(doc, ensure_ascii=False, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"written {a.out}: {len(tools)} tools")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
