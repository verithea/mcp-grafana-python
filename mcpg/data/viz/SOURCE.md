# Источник данных viz-contract

- Модуль: `github.com/grafana/viz-contract v1.25.0` (zip с proxy.golang.org).
- Дата копирования: 2026-12-11.
- `core-panels.json` — соответствие chart → core Grafana panel (save_chart).
- `constants.json` — `coreVersion` и лимиты viz-contract.
- `chart-types.json`, `pick.json`, `chart-options.json` уже лежат в `mcpg/data/`.
- Обновление: отдельный PR, пересчитать sha256, прогнать `test_core_panel.py`.

| Файл | Байт | sha256 |
|---|---:|---|
| `core-panels.json` | 3170 | `14d7a895ade562991a45c441cbff1458c29a59dd086fdbc52bc3ac73390d5658` |
| `constants.json` | 5053 | `538d4e6915c04b71b95f9205e12747efc1d009a45023fb69e41954f337c94642` |
