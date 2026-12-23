# Changelog

## [Unreleased]

### Added
- **Апстрим mcp-grafana v2.10.0 (#49)**: 5 новых контрактов —
  `get_query_schema`, `list_oncall_escalation_chains`, `list_oncall_integrations`,
  `list_oncall_outgoing_webhooks`, `query_datasource`; удалён `get_query_examples`;
  32 расхождения схем выровнены с Go; `default` 88, `ro` 126, `default-ro` 68,
  `dmo`/`plain` 156. 5 новых — честные заглушки (реализации следующими PR).
  `render_grafana_app` 0.2-пути сохраняет внутренний `query_datasource`; публичный
  `query_datasource` — в контрактах. Тесты: `selftest_product.py` 84/84;
  `pytest` 206 passed + 23 subtests. Генератор `gen_tools` не запускался
  (guard на реализованные модули); `_generated`/`_manifest` обновлены точечно.
### Fixed
- **D-3 (#44, security)**: внешние запросы `docs`/`plugin` больше не отправляют
  `Authorization`/`X-Grafana-Org-Id` на `grafana.com`; `HttpTransport` получил
  `grafana_auth` (по умолчанию True), docs/plugin передают False. Тесты —
  `mcpg/tests/test_external_auth.py`.
- **D-4 (#45)**: docs-домен портирован на `mcp-doc-server v1.0.0`:
  `llms-full.txt` (продукты/записи), TF-IDF-поиск, `FetchDoc` с allowlist,
  `.md`-суффиксом и cleanup, outline/excerpt с 1-based строками. Тесты —
  `test_grafanadocs_index.py`, `test_docs_markdown.py`, `test_docs_tool.py`.
  Глобальный кэш индекса и rate limiter Go-пакета не переносились.

### Changed
- Матрица живой проверки: волна 16.12 — **52/152** инструментов, **21/42**
  доменов живьём (локальный стенд Grafana 13.3.1 + Prometheus 2.45.3; docs —
  внешний `grafana.com/llms-full.txt`); отчёт —
  `verification/LIVE_VERIFICATION_20261216.md`.

## [0.2.0] - 2026-12-11

### Added
- **MCP resources**: `resources/list`, `resources/read`, capability `resources` +
  UI-extension; ресурсы `ui://grafana/app.html` и
  `ui://grafana/viz-renderer-<hash16>.js`; protocol-тесты, `_meta.ui.resourceUri`.
- **`render_grafana_app`**: dispatch `query_prometheus`/`get_tempo_trace`/
  внутренний `query_datasource`, schema-on-request, capability gate,
  `structuredContent` для Grafana App.
- **`save_chart`**: core panels из `viz-contract v1.25.0`
  (`core-panels.json`, `constants.json`), сборка панели, create/update dashboard,
  notebook (append panel), конфликты/версии/`save-forbidden`/`save-not-found`.
- Внутренний `query_datasource` (без публичного контракта) — `/api/ds/query`.
- Тесты: `test_resources.py`, `test_core_panel.py`, `test_save_chart.py`,
  `test_render_app.py`; unit 158/158.

### Changed
- Покрытие контрактов Go v2.7.0: **152/152** в `dmo`/`plain`, `ro` 123/123,
  `default` 83, `default-ro` 64; полностью реализованных доменов **42/42**;
  заглушек — **0**.
- Версия пакета: `0.1.0` → **0.2.0** (`mcpg.__version__`, `pyproject.toml`).
- README/CHANGELOG/матрица живой проверки обновлены под 152/152.

## [0.1.0] - 2026-12-11

### Added
- Data-driven selftest: числа берутся из контрактов/реестра/оракулов, 84/84 PASS.
- Оракулы профилей `default` (83 инструмента) и `default-ro` (64).
- Генератор контрактов апстрима `pipeline/gen_upstream_stubs.py` и inventory
  `tools/list` Go v2.7.0 (33 новых контракта, отчёт в коммите).
- Новые домены: notebooks (7/7), charts (`get_chart_options`), tempo
  (`query_tempo_exceptions`), error_tracking (8/8), dbo11y (6/6),
  azure_monitor (3/3), xray (2/2), cloud_watch (5/5), cloud_watch_logs (3/3),
  cloud_logging (4/4), influx_db (1/1), pyroscope (4/4), incident
  (`list_incident_custom_fields`), plugin (`install_plugin`), assistant (1/1),
  agento11y (`manage_agento11y_agents`), loki_label_analyzer (1/1),
  run_panel_query (1/1).
- Восстановлены офлайн-наборы prometheus/search/loki (76+ тестов),
  `scripts/run_unit_tests.py`, Gitea Actions selftest, README.

### Changed
- Покрытие контрактов Go v2.7.0: **150/152** (включая `run_panel_query` из
  PR #34), остаются render_grafana_app и save_chart. Профили: `ro` 123/123,
  `default` 83, `default-ro` 64; полностью реализованных доменов 41 из 42.
- Версия пакета приведена к `0.1.0` (`mcpg.__version__` и `pyproject.toml`).

### Fixed
- D-1: POST-форма Prometheus заменена на GET с query-параметрами; живая
  приёмка 7/7.
- D-2: `list_prometheus_label_names` ходит на `/api/v1/labels`, не на
  `/api/v1/label//values`.
- Loki: при 404 datasource-proxy запрос повторяется через `/resources`.

## [Unreleased]

