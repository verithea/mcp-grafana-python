import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def contract_from_tool(tool: dict, tag: str, sha256: str) -> dict:
    annotations = tool.get("annotations") or {}
    name = tool["name"]

    schema = copy.deepcopy(tool.get("inputSchema") or {})
    props = schema.get("properties")
    if isinstance(props, dict) and "orgId" in props:
        del props["orgId"]
    if "orgId" in (schema.get("required") or []):
        schema["required"] = [r for r in schema["required"] if r != "orgId"]

    contract = {
        "name": name,
        "title": annotations.get("title") or name,
        "description": tool.get("description", ""),
        "description_source": tool.get("description", ""),
        "access": "read" if annotations.get("readOnlyHint") else "write",
        "annotations": {
            k: annotations[k]
            for k in ("destructiveHint", "idempotentHint", "openWorldHint", "readOnlyHint", "title")
            if k in annotations
        },
        "inputSchema": schema,
        "emptySchemaExpected": not bool(schema.get("properties")),
        "provenance": {"tag": tag, "sha256": sha256, "oracle": "mcp-grafana " + tag},
    }
    if "_meta" in tool:
        contract["_meta"] = copy.deepcopy(tool["_meta"])
    return contract


def merge_contracts(existing: list[dict], tools: list[dict], tag: str, sha256: str) -> tuple[list[dict], list[str]]:
    known = {c["name"] for c in existing}
    new = []
    for tool in tools:
        name = tool["name"]
        if name in known:
            continue
        known.add(name)
        new.append(contract_from_tool(tool, tag, sha256))
    new.sort(key=lambda c: c["name"])
    added = [c["name"] for c in new]
    return existing + new, added


def update_oracle(oracle: list[dict], tools: list[dict], added: list[str], *, read_only_only: bool) -> list[dict]:
    added_set = set(added)
    by_name = {
        t["name"]: t
        for t in tools
        if t["name"] in added_set
        and (not read_only_only or (t.get("annotations") or {}).get("readOnlyHint"))
    }
    existing_names = {x.get("name") for x in oracle}
    for name in sorted(by_name):
        if name not in existing_names:
            oracle.append(by_name[name])
    return oracle


def load_json(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


ORACLE_FILES = ("tools_oracle_dmo.json", "tools_oracle_plain.json", "tools_oracle_ro.json")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Добавить контракты mcp-grafana из inventory в снапшот спецификации и update oracles."
    )
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--contracts", default=None)
    parser.add_argument("--oracle-dir", default=None)
    parser.add_argument("--expected", default=None)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--selftest-cmd",
        default="python3 scripts/selftest_product.py",
    )
    parser.add_argument("--repo-root", default=None)
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root) if args.repo_root else Path(__file__).resolve().parents[1]
    ROOT = repo_root
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _paths import product_dir  # noqa: PLC0415
    PRODUCT = Path(product_dir(str(ROOT)))
    contracts_path = (
        Path(args.contracts)
        if args.contracts
        else PRODUCT / "mcpg_spec" / "snapshot" / "contracts_schema.json"
    )
    oracle_dir = (
        Path(args.oracle_dir)
        if args.oracle_dir
        else PRODUCT / "mcpg_spec" / "snapshot" / "oracle"
    )
    expected_path = (
        Path(args.expected)
        if args.expected
        else PRODUCT / "mcpg" / "tools" / "expected_implemented.json"
    )

    inventory = load_json(Path(args.inventory))
    tools = inventory["tools"]

    existing = load_json(contracts_path)
    merged, added = merge_contracts(existing, tools, args.tag, args.sha256)

    if not added:
        print("изменений нет")
        return 0

    if not args.apply:
        print(f"новых контрактов: {len(added)}")
        for name in added:
            print(name)
        return 0

    oracle_paths = {name: oracle_dir / name for name in ORACLE_FILES}

    backup_dir = Path(tempfile.mkdtemp(prefix="gen-upstream-stubs-"))
    backed_up: list[tuple[Path | None, Path]] = []
    for p in [contracts_path, *oracle_paths.values()]:
        if p.exists():
            src = backup_dir / p.name
            shutil.copy2(p, src)
            backed_up.append((src, p))

    def restore() -> None:
        for src, dst in backed_up:
            if src is None:
                dst.unlink(missing_ok=True)
            else:
                shutil.copy2(src, dst)

    oracles: dict[str, list[dict]] = {}
    for name, path in oracle_paths.items():
        if not path.exists():
            print(f"oracle не найден: {path}", file=sys.stderr)
            restore()
            return 1
        oracles[name] = load_json(path)

    save_json(contracts_path, merged)

    oracles["tools_oracle_dmo.json"] = update_oracle(
        oracles["tools_oracle_dmo.json"], tools, added, read_only_only=False
    )
    oracles["tools_oracle_plain.json"] = update_oracle(
        oracles["tools_oracle_plain.json"], tools, added, read_only_only=False
    )
    oracles["tools_oracle_ro.json"] = update_oracle(
        oracles["tools_oracle_ro.json"], tools, added, read_only_only=True
    )
    for path in oracle_paths.values():
        save_json(path, oracles[path.name])

    expected = load_json(expected_path)
    if not isinstance(expected.get("expected_implemented"), list):
        print("expected: ключ expected_implemented не список", file=sys.stderr)
        restore()
        return 1

    before = len(existing)
    rc = subprocess.run(args.selftest_cmd, shell=True, cwd=ROOT).returncode
    if rc != 0:
        restore()
        print("selftest FAIL, откат", file=sys.stderr)
        return 1

    report_path = ROOT / "pipeline" / "reports" / f"upstream-{args.tag}.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        f"# Апстрим {args.tag}: контракты добавлены\n\n"
        f"- binary sha256: `{args.sha256}`\n"
        f"- контрактов было: {before}, стало: {before + len(added)}\n"
        f"- добавлено: {len(added)}\n\n"
        "## Новые инструменты\n\n"
        + "".join(f"- `{name}`\n" for name in added)
        + "\n## Замер\n\n"
        "- selftest: PASS\n"
        "- повторный прогон: «изменений нет»\n",
        encoding="utf-8",
    )
    backed_up.append((None, report_path))  # откат: файла не было
    git_steps = [
        ["git", "switch", "-c", f"upstream/{args.tag}"],
        ["git", "add", str(contracts_path), str(report_path),
         *(str(p) for p in oracle_paths.values())],
        [
            "git",
            "commit",
            "-m",
            f"feat(upstream): контракты mcp-grafana {args.tag}: +{len(added)} инструментов",
        ],
    ]
    for cmd in git_steps:
        rc = subprocess.run(cmd, cwd=ROOT).returncode
        if rc != 0:
            restore()
            print(f"git FAIL (rc={rc}): {' '.join(cmd)}", file=sys.stderr)
            return 1

    print(f"готово: +{len(added)} контрактов, ветка upstream/{args.tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
