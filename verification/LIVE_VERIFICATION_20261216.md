# Живая проверка 16.12.2026 — локальный стенд Grafana + Prometheus

**Дата:** 2026-12-16 · **Версия порта:** 0.2.0 · **Профиль:** `dmo`
**Стенд:** локальный, изолированный: Grafana 13.3.1 (commit `da3aa3ff`),
Prometheus 2.45.3; один datasource `prom-local` → `http://127.0.0.1:19090`
(UID `eg7fr81y93rpcf`). Администратор и пароль — локальные, в репозиторий не
попадают. Grafana: 127.0.0.1:13000, Prometheus: 127.0.0.1:19090.
**Клиент:** stdio MCP (`initialize` → `tools/call`), профиль `dmo` для записи;
на каждый вызов проверялись `isError` и текст ответа.

## Зачем

Матрица `docs/LIVE_VERIFICATION_MATRIX.md` отмечала живьём только prometheus.
16.12 поднят локальный стенд и выполнен расширенный живой прогон: проверялись
домены, которым не нужны отсутствующие бэкенды (Loki, Tempo, SQL, облачные
app-плагины). Цель — не заменить стенд команды, а закрыть офлайн-статусы там, где
живой Grafana может дать ответ сейчас.

## Итог

- Живьём проверено **52 инструмента в 21 домене** (из 152/42).
- Полностью/частично живьём: `admin` (4/9), `alerting` (3 читающих),
  `annotation` (5/5), `api` (1), `config` (1), `dashboard` (5/5),
  `datasource` (5/5), `docs` (2/2), `examples` (1), `folder` (1), `loki_label_analyzer` (1,
  статический режим), `navigation` (1), `plugin` (2: `get_plugin`, `search_plugin_information`),
  `prometheus` (6/6), `provisioning` (1), `rendering` (3/4),
  `run_panel_query` (1), `search` (2/2), `snapshot` (4/4), `unassigned`
  (3: `alerting_manage_routing`, `alerting_silences_read`,
  `list_dashboard_versions`), `user` (1).
- Найден и исправлен дефект D-3 (#44): внешние запросы `docs`/`plugin` несут
  креды Grafana на `grafana.com`. После исправления `search_plugin_information`
  получает каталог без кредов.
- Найден и исправлен дефект D-4 (#45): docs-инструменты переведены на
  `https://grafana.com/llms-full.txt` (порт `mcp-doc-server v1.0.0`): парсинг
  продуктов/записей, TF-IDF-поиск, `FetchDoc` с allowlist, `.md`-суффиксом и
  cleanup, outline/excerpt с 1-based строками. Живой повтор: `search_docs`
  (26 продуктов, поиск) и `get_doc` (оглавление/фрагмент) — `isError=false`.

## Что проверено живьём

Кратко по доменам (полный построчный статус — в матрице):

| Домен | Проверено | Замечания |
|---|---|---|
| `admin` | `get_resource_description`, `get_resource_permissions`, `list_teams`, `list_users_by_org` | Роли (`list_all_roles`, `get_role_details`, `get_role_assignments`, `list_user_roles`, `list_team_roles`) — 404: в OSS 13.3.1 нет `/api/access-control/roles` |
| `alerting` | `alerting_rules_read` (list), `alerting_silences_read` (list), `alerting_manage_routing` (get_contact_points / get_notification_policies / get_time_intervals) | Записи не проверялись |
| `annotation` | create/get/update/delete, `get_annotation_tags` | полный CRUD |
| `api` | `grafana_api_request` GET `/api/health` | POST/PUT/PATCH/DELETE запрещены в порте (read-only GET-only вариант), это ограничение порта, не стенда |
| `config` | `suggest_loki_alloy_label_config` | статический режим |
| `dashboard` | `get_dashboard_by_uid`, `get_dashboard_panel_queries`, `get_dashboard_property`, `get_dashboard_summary`, `update_dashboard`; плюс `list_dashboard_versions`, `run_panel_query` | dashboard создан `save_chart`, панель barchart |
| `datasource` | `list_datasources`, `get_datasource`, `check_datasources_health`, `create_datasource`, `update_datasource` | двухшаговый флоу `schemaReviewed` пройден |
| `docs` | `search_docs`, `get_doc` | live `grafana.com/llms-full.txt`: 26 продуктов, 7978 записей; поиск/страница — OK |
| `examples` | `get_query_examples` | — |
| `folder` | `create_folder`, `search_folders` | создан тестовый folder |
| `loki_label_analyzer` | `analyze_loki_labels` | статический режим (`labels`); live Loki не проверялся |
| `navigation` | `generate_deeplink` | explore-ссылка |
| `plugin` | `get_plugin`, `search_plugin_information` | `get_plugin` — OK; `search_plugin_information` — OK после фикса D-3 |
| `prometheus` | все 6: metric names/metadata, label names/values, query, histogram | локальный Prometheus 2.45.3 |
| `provisioning` | `list_provisioning_repositories` | пусто; `validate_provisioning_file` — отрицательный кейс `repo not found` |
| `rendering` | `get_chart_options`, `save_chart` (dashboard), `render_grafana_app` (capability gate + dispatch `query_prometheus`) | `get_panel_image` — 500: нет image renderer; App-хост не проверялся |
| `search` | `search_dashboards`, `search_folders` | — |
| `snapshot` | create/list/get/delete | полный CRUD |
| `user` | `user_info` | — |

## Ограничения и не-дефекты

- **Grafana Cloud app-плагины отсутствуют**: `list_incidents`,
  `list_incident_custom_fields`, `list_alert_groups`, `get_assertions` → 404
  («Plugin not found»). Проверять на стенде с установленными плагинами.
- **Notebooks**: `list_notebooks` → 403 (`notebooks.dashboard.grafana.app is
  forbidden`); в OSS 13.3.1 feature не активна. `save_chart` notebook-путь не
  проверялся.
- **Image renderer** отсутствует: `get_panel_image` → HTTP 500.
- **Provisioning**: позитивный `validate_provisioning_file` не проверялся —
  на стенде нет provisioning-репозитория.
- **RBAC**: роли/назначения требуют `/api/access-control/roles`; в OSS-сборке
  эндпоинта нет (404).

## Дефекты

- **D-3 (#44, security):** `HttpTransport.build_headers` добавлял `Authorization`
  и `X-Grafana-Org-Id` к абсолютным внешним URL. `docs.fetch_url` и
  `plugin.fetch_catalog` вызывают `grafana.com`; с любым Basic/Bearer
  заголовком каталог отвечает 401 (без него — 200). Исправление — передавать
  `grafana_auth=False` для внешних запросов; тесты в
  `mcpg/tests/test_external_auth.py`.
- **D-4 (#45, fixed):** порт `grafanadocs v1.0.0`: индекс `llms-full.txt`,
  TF-IDF-поиск, `FetchDoc` (allowlist, `.md`, cleanup), outline/excerpt 1-based.
  Глобальный кэш индекса и rate limiter Go-пакета не переносились.

## Проверка исправления D-3

- `python3 scripts/run_unit_tests.py` → **Ran 206 tests, OK**
  (exit 0); с D-3/D-4 добавлены `test_external_auth.py`, `test_grafanadocs_index.py`,
  `test_docs_markdown.py`, `test_docs_tool.py`.
- `python3 scripts/selftest_product.py` → **84/84 PASS**
  (exit 0).
- Мутанты (вручную, файлы восстановлены):
  - убрать `grafana_auth=False` из `docs.fetch_url` →
    `test_fetch_url_carries_no_grafana_auth` FAILED (1 failure);
  - в `transport.build_headers` заменить `if grafana_auth:` на `if True:` →
    FAILED 3 (docs/plugin/direct external).
- Живой повтор после фикса: `search_plugin_information` → `isError=false`
  (каталог grafana.com, без кредов); smoke-часть `verification/smoke_mcpg.py`
  — все вызовы `isError=false`.

## Проверка исправления D-4

- `python3 scripts/run_unit_tests.py` → **Ran 206 tests, OK**
  (exit 0); `selftest_product.py` → **84/84 PASS**.
- Живой `grafana.com`: `load_index` → 7978 записей / 26 продуктов;
  `search_docs {}` → products; `search_docs` с `query="tempo configuration"` →
  results; `get_doc` (`outline_only` и фрагмент) → `isError=false`.
  Запуск: stdio-сервер `python3 -m mcpg --serve --profile dmo` с фиктивным
  `--grafana-url` (docs в Grafana не ходят); вызовы `search_docs`/`get_doc`
  идут на `grafana.com`.
- Повтор с канонического URL: `search_docs` по `prometheus alerting` → URL
  `.../prometheus/alerting.md`; `get_doc` по тому же URL без `.md` → `.md`
  добавляется, `outline_only` отдаёт заголовки, секция `Before you begin`
  возвращается; `isError=false`.
- Мутанты (вручную, файлы восстановлены):
  - вернуть `DEFAULT_DOCS_INDEX_URL` на `docs-index.json` → тест URL FAILED;
  - убрать фильтр `https://grafana.com/` в `parse_index` → тест entries FAILED;
  - отключить `_strip_shortcodes` в `cleanup` → тест cleanup FAILED.

## Воспроизведение

1. Стенд: Grafana 13.3.1 + Prometheus 2.45.3 (self-scrape); в Grafana создан
   Prometheus-datasource `prom-local`.
2. Запуск порта:
   `GRAFANA_URL=http://127.0.0.1:13000 GRAFANA_USERNAME=admin GRAFANA_PASSWORD=<локальный> python3 -m mcpg --serve --profile dmo`.
3. Вызовы — через stdio MCP (`initialize` с `protocolVersion: 2025-06-18`,
   `tools/call`); smoke-часть — `verification/smoke_mcpg.py`, расширенный прогон
   — тем же клиентом по вызовам из таблицы выше.
4. Результат: `search_plugin_information` после D-3 возвращает каталог;
   `search_docs`/`get_doc` после D-4 работают с `llms-full.txt`; остальные
   перечисленные вызовы — `isError=false`.
