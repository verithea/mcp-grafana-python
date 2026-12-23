#!/usr/bin/env python3
"""Самотест pipeline/gen_upstream_stubs.py: чистые функции и dry-run.

Запуск: python3 pipeline/tests/test_gen_upstream.py
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "gen_upstream_stubs", ROOT / "pipeline" / "gen_upstream_stubs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


G = _load()


def _tool(name: str, read_only: bool = True) -> dict:
    return {
        "name": name,
        "description": "d",
        "annotations": {
            "readOnlyHint": read_only,
            "destructiveHint": not read_only,
            "idempotentHint": True,
            "openWorldHint": False,
            "title": name.upper(),
        },
        "inputSchema": {
            "type": "object",
            "properties": {"orgId": {"type": "integer"}, "q": {"type": "string"}},
            "required": ["orgId"],
        },
        "_meta": {"k": 1},
    }


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def test_contract_from_tool() -> None:
    c = G.contract_from_tool(_tool("x"), "v1", "sha")
    props = c["inputSchema"]["properties"]
    assert "orgId" not in props and "q" in props
    assert "orgId" not in c["inputSchema"].get("required", [])
    assert c["access"] == "read"
    assert set(c["annotations"]) == {
        "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint", "title"}
    assert c["provenance"] == {"tag": "v1", "sha256": "sha", "oracle": "mcp-grafana v1"}
    assert c["emptySchemaExpected"] is False
    assert c["_meta"] == {"k": 1}
    t = _tool("e")
    t["inputSchema"] = {"type": "object"}
    assert G.contract_from_tool(t, "v1", "sha")["emptySchemaExpected"] is True


def test_merge_contracts() -> None:
    existing = [G.contract_from_tool(_tool("z"), "v1", "sha")]
    before = copy.deepcopy(existing)
    tools = [_tool("b"), _tool("a"), _tool("z")]
    merged, added = G.merge_contracts(existing, tools, "v1", "sha")
    assert len(merged) == 3
    assert added == ["a", "b"]
    assert existing == before


def test_update_oracle() -> None:
    tools = [_tool("read"), _tool("write", read_only=False)]
    oracle: list = []
    G.update_oracle(oracle, tools, ["read", "write"], read_only_only=False)
    assert [x["name"] for x in oracle] == ["read", "write"]
    G.update_oracle(oracle, tools, ["read", "write"], read_only_only=True)
    assert [x["name"] for x in oracle] == ["read", "write"]  # без дублей
    ro: list = []
    G.update_oracle(ro, tools, ["read", "write"], read_only_only=True)
    assert [x["name"] for x in ro] == ["read"]


def _setup(td: Path, contracts, expected=None):
    inv = td / "inventory.json"
    con = td / "contracts.json"
    odir = td / "oracles"
    odir.mkdir()
    exp = td / "expected.json"
    _write(inv, {"tools": [_tool("t")]})
    _write(con, contracts)
    _write(exp, expected or {"expected_implemented": []})
    for name in ("dmo", "plain", "ro"):
        _write(odir / f"tools_oracle_{name}.json", [])
    return inv, con, odir, exp


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_main_dry_run_and_no_changes() -> None:
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        inv, con, odir, exp = _setup(td, [])
        before = _snapshot(td)
        rc = G.main(["--inventory", str(inv), "--contracts", str(con),
                     "--oracle-dir", str(odir), "--expected", str(exp),
                     "--tag", "v9.9.9", "--sha256", "00"])
        assert rc == 0 and _snapshot(td) == before, "dry-run не должен писать"

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        contract = G.contract_from_tool(_tool("t"), "v1", "sha")
        inv, con, odir, exp = _setup(td, [contract])
        before = _snapshot(td)
        rc = G.main(["--inventory", str(inv), "--contracts", str(con),
                     "--oracle-dir", str(odir), "--expected", str(exp),
                     "--tag", "v9.9.9", "--sha256", "00"])
        assert rc == 0 and _snapshot(td) == before, "при отсутствии изменений писать нельзя"


def main() -> int:
    test_contract_from_tool()
    test_merge_contracts()
    test_update_oracle()
    test_main_dry_run_and_no_changes()
    print("gen_upstream_stubs self-test: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
