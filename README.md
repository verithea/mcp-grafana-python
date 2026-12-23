# mcpg — Grafana MCP server in Python

A Python port of the official [`grafana/mcp-grafana`](https://github.com/grafana/mcp-grafana) MCP server (contracts from Go **v2.10.0**). No compiled binaries, no Go toolchain, stdlib only, Python 3.9+ — built for Python projects where a prebuilt binary is not an option.

## Why

- **Python stack**: one runtime, one dependency manager; works with FastMCP clients.
- **No binaries in CI/CD**: source you can build, audit and patch.
- **Read-only profile** (`ro`, 126 tools) for agents that must never write to Grafana.
- **Machine-readable contracts**: every tool is described in `mcpg_spec/snapshot/`, checked by md5 and diffed against upstream daily.

## Status (measured 21 Dec 2026; live wave 16 Dec 2026)

| Metric | Value | How it is checked |
|---|---|---|
| Contracts (Go v2.10.0) | **156** tools | `python3 -m mcpg --list-tools` |
| Implemented (`dmo`/`plain`) | **151 of 156** (5 honest stubs) | `python3 scripts/selftest_product.py` |
| Read-only (`ro`) | **126 of 126** | same run |
| `default` / `default-ro` | 88 / 68 | same run |
| Offline tests | **84/84 PASS** | `python3 scripts/selftest_product.py` |
| Live check (stand) | **51/156** on 16 Dec; wave 21 Dec — **53/156** | `verification/LIVE_VERIFICATION_20261216.md` |
| External dependencies | none (stdlib only) | `pyproject.toml` |

The 5 new v2.10.0 contracts (`get_query_schema`, `list_oncall_escalation_chains`, `list_oncall_integrations`, `list_oncall_outgoing_webhooks`, `query_datasource`) are deliberately left as **honest stubs** — an empty answer with an explanation beats a silently wrong one. All 152 v2.7.0 contracts are implemented; `get_query_examples` was removed in v2.10.0.

## Quick start

```bash
# from the repository root (or: pip install .)
python3 -m mcpg --list-tools                 # 156 lines
python3 -m mcpg --describe query_prometheus  # tool schema
python3 -m mcpg --spec-info                  # contract provenance

# MCP server over stdio
GRAFANA_API_KEY=<key> python3 -m mcpg --serve --grafana-url https://grafana.example
python3 -m mcpg --serve --profile ro         # read-only profile
```

Package install: `pip install .` → command `mcpg`.

## How it works

1. **Contracts before code** — tool name, input/output schema, domain, access (`ro`/`dmo`) live in `mcpg_spec/snapshot/`; the snapshot is checked by md5. No tool-name literals inside handlers: the contract ↔ implementation link goes through the Go handler name (`provenance.handler`), verified by a separate test.
2. **Thin handlers** — domain logic in `mcpg/tools/<domain>.py`, shared time/response/error helpers in `mcpg/tools/_util.py`.
3. **Three layers of checking** — `scripts/selftest_product.py` (84/84), contract snapshot md5, live stand run and `pipeline/check_upstream.py` (daily upstream diff + issue on drift).

## Layout

```
mcpg/                 the package (handlers, CLI, spec loader)
mcpg_spec/            machine-readable contracts and snapshot (md5)
scripts/              selftest_product.py and build helpers
pipeline/             upstream diff/report tools and reports
verification/         live stand reports and smoke script
docs/                 design notes and live verification matrix
third_party/          upstream license (grafana/mcp-grafana)

LICENSE               Apache-2.0
NOTICE                attribution
CHANGELOG.md
```

## License

Apache-2.0 — see `LICENSE`. Upstream license: `third_party/mcp-grafana-LICENSE`. See `NOTICE` for attribution.

## Release build

The public tree is assembled deterministically by the export/gate tooling in the source
repository (`pipeline/README.md`, section "Публичный экспорт" — public export): a
whitelist of product files and docs, a fail-closed sanitizer gate, and offline tests
(`selftest_product.py`, `run_unit_tests.py`) executed inside the assembled tree.
