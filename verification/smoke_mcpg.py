#!/usr/bin/env python3
"""Живой smoke Python-порта mcpg через stdio MCP (только чтение).

Запускает `python3 -m mcpg --serve --profile ro` и вызывает безопасные
read-инструменты. Пароль Grafana берётся из файла (GRAFANA_PASSWORD_FILE, по
умолчанию ~/.config/mcpg/grafana.password) или переменной GRAFANA_PASSWORD.

Пример:
    GRAFANA_URL=http://localhost:3000 GRAFANA_USER=admin \
    python3 verification/smoke_mcpg.py
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from _paths import product_dir  # noqa: E402

PROD = product_dir(ROOT)
URL = os.environ.get("GRAFANA_URL", "http://localhost:3000")
USER = os.environ.get("GRAFANA_USER", "admin")
PW = os.environ.get("GRAFANA_PASSWORD") or open(
    os.environ.get("GRAFANA_PASSWORD_FILE",
                   os.path.expanduser("~/.config/mcpg/grafana.password"))).read().strip()

DS_UID = os.environ.get("GRAFANA_DS_UID", "vm")
DASH_UID = os.environ.get("GRAFANA_DASH_UID", "infra-hosts")
CALLS = [
    ("list_datasources", {}),
    ("search_dashboards", {"query": ""}),
    *([("get_dashboard_by_uid", {"uid": DASH_UID})] if DASH_UID else []),
    ("check_datasources_health", {}),
    ("list_prometheus_metric_names", {"datasourceUid": DS_UID, "regex": ".*"}),
    ("list_prometheus_label_values", {"datasourceUid": DS_UID, "labelName": "job"}),
    ("list_prometheus_label_names", {"datasourceUid": DS_UID}),
    ("query_prometheus", {"datasourceUid": DS_UID, "expr": "prometheus_build_info",
                          "endTime": "now", "queryType": "instant"}),
]


def main():
    cmd = [sys.executable, "-m", "mcpg", "--serve", "--grafana-url", URL,
           "--basic-user", USER, "--basic-password", PW, "--profile", "ro"]
    p = subprocess.Popen(cmd, cwd=PROD, env=dict(os.environ, PYTHONPATH=PROD),
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, bufsize=1)
    rid = 0

    def rpc(method, params=None):
        nonlocal rid
        rid += 1
        req = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            req["params"] = params
        p.stdin.write(json.dumps(req) + "\n")
        p.stdin.flush()
        line = p.stdout.readline()
        if not line:
            raise RuntimeError("нет ответа: " + p.stderr.read()[-500:])
        return json.loads(line)

    try:
        r = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                               "clientInfo": {"name": "smoke", "version": "0"}})
        print("initialize:", r["result"]["serverInfo"])
        tools = rpc("tools/list")["result"]["tools"]
        print("tools/list:", len(tools))
        for name, args in CALLS:
            r = rpc("tools/call", {"name": name, "arguments": args})
            if "error" in r:
                print(f"{name}: RPC_ERROR {r['error'].get('message', '')[:200]}")
                continue
            res = r["result"]
            text = next((c.get("text", "") for c in res.get("content", [])
                         if c.get("type") == "text"), "")
            print(f"{name}: isError={res.get('isError')} len={len(text)} "
                  f"head={text[:160].replace(chr(10), ' ')}")
    finally:
        p.stdin.close()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()


if __name__ == "__main__":
    main()
