# Матрица живой проверки — 2026-12-11, обновлена 2026-12-21

Статусы: **живьём** — проверено на стенде; **офлайн** — unit/selftest, живой проверки не было (или живой вызов вернул ошибку — см. результат). 16.12: волна 2 на локальном стенде Grafana 13.3.1 + Prometheus 2.45.3; отчёт — `verification/LIVE_VERIFICATION_20261216.md`. 21.12: контрактный апдейт v2.10.0 (156; 5 новых заглушек); живой прогон не повторялся.

| Домен | Инструмент | Живьём/офлайн | Результат |
|---|---|---|---|
| `admin` | `get_resource_description` | живьём | 16.12: локальный стенд — OK |
| `admin` | `get_resource_permissions` | живьём | 16.12: teams/dashboards — OK |
| `admin` | `get_role_assignments` | офлайн | 16.12: живой вызов → 404 (OSS 13.3.1: нет RBAC API) |
| `admin` | `get_role_details` | офлайн | 16.12: живой вызов → 404 (OSS 13.3.1: нет RBAC API) |
| `admin` | `list_all_roles` | офлайн | 16.12: живой вызов → 404 (OSS 13.3.1: нет /api/access-control/roles) |
| `admin` | `list_team_roles` | офлайн | 16.12: живой вызов → 404 (OSS 13.3.1: нет RBAC API) |
| `admin` | `list_teams` | живьём | 16.12: локальный стенд — OK |
| `admin` | `list_user_roles` | офлайн | 16.12: живой вызов → 404 (OSS 13.3.1: нет RBAC API) |
| `admin` | `list_users_by_org` | живьём | 16.12: локальный стенд — OK |
| `agento11y` | `agento11y_manage_conversations` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `agento11y` | `agento11y_manage_eval_collections` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `agento11y` | `agento11y_manage_eval_rules` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `agento11y` | `agento11y_manage_evaluators` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `agento11y` | `agento11y_manage_experiments` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `agento11y` | `agento11y_manage_generations` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `agento11y` | `agento11y_manage_test_suites` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `alerting` | `alerting_rules_read` | живьём | 16.12: list — OK (пусто) |
| `alerting` | `alerting_rules_write` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `annotation` | `create_annotation` | живьём | 16.12: локальный стенд — OK |
| `annotation` | `delete_annotation` | живьём | 16.12: локальный стенд — OK |
| `annotation` | `get_annotation_tags` | живьём | 16.12: локальный стенд — OK |
| `annotation` | `get_annotations` | живьём | 16.12: локальный стенд — OK |
| `annotation` | `update_annotation` | живьём | 16.12: локальный стенд — OK |
| `api` | `grafana_api_request` | живьём | 16.12: GET /api/health — OK; POST и др. запрещены (в порте read-only GET-only) |
| `asserts` | `get_assertions` | офлайн | 16.12: живой вызов → 404 (нет Asserts plugin) |
| `assistant` | `ask_assistant` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `azure_monitor` | `query_azure_log_analytics` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `azure_monitor` | `query_azure_monitor_metrics` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `azure_monitor` | `query_azure_resource_graph` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_logging` | `list_cloud_logging_buckets` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_logging` | `list_cloud_logging_projects` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_logging` | `list_cloud_logging_views` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_logging` | `query_cloud_logging` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch` | `list_cloudwatch_dimension_values` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch` | `list_cloudwatch_dimensions` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch` | `list_cloudwatch_metrics` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch` | `list_cloudwatch_namespaces` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch` | `query_cloudwatch` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch_logs` | `list_cloudwatch_log_group_fields` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch_logs` | `list_cloudwatch_log_groups` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `cloud_watch_logs` | `query_cloudwatch_logs` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `config` | `suggest_loki_alloy_label_config` | живьём | 16.12: локальный стенд — OK |
| `dashboard` | `get_dashboard_by_uid` | живьём | 16.12: локальный стенд — OK |
| `dashboard` | `get_dashboard_panel_queries` | живьём | 16.12: локальный стенд — OK |
| `dashboard` | `get_dashboard_property` | живьём | 16.12: локальный стенд — OK |
| `dashboard` | `get_dashboard_summary` | живьём | 16.12: локальный стенд — OK |
| `dashboard` | `update_dashboard` | живьём | 16.12: локальный стенд — OK |
| `datasource` | `check_datasources_health` | живьём | 16.12: OK (Prometheus Successfully queried) |
| `datasource` | `create_datasource` | живьём | 16.12: двухшаговый флоу schemaReviewed — OK |
| `datasource` | `get_datasource` | живьём | 16.12: локальный стенд — OK |
| `datasource` | `list_datasources` | живьём | 16.12: локальный стенд — OK |
| `datasource` | `update_datasource` | живьём | 16.12: двухшаговый флоу schemaReviewed — OK |
| `dbo11y` | `get_dbo11y_instance` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `dbo11y` | `get_dbo11y_instance_detail` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `dbo11y` | `get_dbo11y_query_detail` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `dbo11y` | `list_dbo11y_instances` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `dbo11y` | `list_dbo11y_recommendations` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `dbo11y` | `list_dbo11y_top_queries` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `docs` | `get_doc` | живьём | 16.12: OK (llms-full.txt; страница + cleanup, оглавление/секции) |
| `docs` | `search_docs` | живьём | 16.12: OK (llms-full.txt; 26 продуктов, поиск) |
| `elasticsearch` | `query_elasticsearch` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_errors_read` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_errors_write` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_heatmaps_read` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_heatmaps_write` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_projects_read` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_projects_write` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_sourcemaps_read` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `error_tracking` | `error_tracking_sourcemaps_write` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `folder` | `create_folder` | живьём | 16.12: локальный стенд — OK |
| `graphite` | `list_graphite_metrics` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `graphite` | `list_graphite_tags` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `graphite` | `query_graphite` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `graphite` | `query_graphite_density` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `incident` | `add_activity_to_incident` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `incident` | `create_incident` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `incident` | `get_incident` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `incident` | `list_incidents` | офлайн | 16.12: живой вызов → 404 (нет Incident plugin) |
| `incident` | `update_incident` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `influx_db` | `query_influxdb` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `loki` | `list_loki_label_names` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `loki` | `list_loki_label_values` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `loki` | `query_loki_logs` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `loki` | `query_loki_patterns` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `loki` | `query_loki_stats` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `loki_label_analyzer` | `analyze_loki_labels` | живьём | 16.12: статический режим (labels) — OK; live Loki не проверялся |
| `navigation` | `generate_deeplink` | живьём | 16.12: локальный стенд — OK |
| `notebook` | `create_notebook` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `notebook` | `delete_notebook` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `notebook` | `get_notebook_by_uid` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `notebook` | `list_notebooks` | офлайн | 16.12: живой вызов → 403 (notebooks API forbidden в OSS 13.3.1) |
| `notebook` | `render_notebook_pdf` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `notebook` | `search_notebooks` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `notebook` | `update_notebook` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `on_call` | `get_alert_group` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `on_call` | `get_current_oncall_users` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `on_call` | `get_oncall_shift` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `on_call` | `list_alert_groups` | офлайн | 16.12: живой вызов → 404 (нет плагина OnCall) |
| `on_call` | `list_oncall_schedules` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `on_call` | `list_oncall_teams` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `on_call` | `list_oncall_users` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `on_call` | `update_alert_group` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `plugin` | `get_plugin` | живьём | 16.12: OK (встроенный prometheus) |
| `plugin` | `install_plugin` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `plugin` | `search_plugin_information` | живьём | 16.12: OK после исправления D-3 (каталог без кредов Grafana) |
| `prometheus` | `list_prometheus_label_names` | живьём | 7/7 live-запросов (10–11.12); 16.12: локальный стенд — OK |
| `prometheus` | `list_prometheus_label_values` | живьём | 7/7 live-запросов (10–11.12); 16.12: локальный стенд — OK |
| `prometheus` | `list_prometheus_metric_metadata` | живьём | 7/7 live-запросов (10–11.12); 16.12: локальный стенд — OK |
| `prometheus` | `list_prometheus_metric_names` | живьём | 7/7 live-запросов (10–11.12); 16.12: локальный стенд — OK |
| `prometheus` | `query_prometheus` | живьём | 7/7 live-запросов (10–11.12); 16.12: локальный стенд — OK |
| `prometheus` | `query_prometheus_histogram` | живьём | 7/7 live-запросов (10–11.12); 16.12: локальный стенд — OK |
| `provisioning` | `list_provisioning_repositories` | живьём | 16.12: OK (пусто) |
| `provisioning` | `validate_provisioning_file` | живьём | 16.12: локальный стенд — OK |
| `pyroscope` | `list_pyroscope_label_names` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `pyroscope` | `list_pyroscope_label_values` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `pyroscope` | `list_pyroscope_profile_types` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `pyroscope` | `query_pyroscope` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `quickwit` | `query_quickwit` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `rendering` | `get_chart_options` | живьём | 16.12: локальный стенд — OK |
| `rendering` | `get_panel_image` | офлайн | 16.12: живой вызов → 500 (нет image renderer plugin) |
| `rendering` | `render_grafana_app` | живьём | 16.12: capability gate + dispatch query_prometheus — OK; App-хост не проверялся |
| `rendering` | `save_chart` | живьём | 16.12: dashboard create + панель barchart — OK; notebook-путь не проверялся |
| `run_panel_query` | `run_panel_query` | живьём | 16.12: панель Prometheus — OK |
| `search` | `search_dashboards` | живьём | 16.12: локальный стенд — OK |
| `search` | `search_folders` | живьём | 16.12: локальный стенд — OK |
| `snapshot` | `create_snapshot` | живьём | 16.12: локальный стенд — OK |
| `snapshot` | `delete_snapshot` | живьём | 16.12: локальный стенд — OK |
| `snapshot` | `get_snapshot` | живьём | 16.12: локальный стенд — OK |
| `snapshot` | `list_snapshots` | живьём | 16.12: локальный стенд — OK |
| `sql` | `describe_sql_table` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `sql` | `list_sql_databases` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `sql` | `list_sql_tables` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `sql` | `query_sql` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `diff_tempo_traces` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `get_tempo_trace` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `get_tempo_traceql_docs` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `list_tempo_attribute_names` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `list_tempo_attribute_values` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `query_tempo_exceptions` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `query_tempo_metrics` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `tempo` | `search_tempo_traces` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `unassigned` | `agento11y_manage_agents` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `unassigned` | `alerting_manage_routing` | живьём | 16.12: get_contact_points/get_notification_policies/get_time_intervals — OK |
| `unassigned` | `alerting_routing_write` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `unassigned` | `alerting_silences_read` | живьём | 16.12: list — OK (пусто) |
| `unassigned` | `alerting_silences_write` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `unassigned` | `list_dashboard_versions` | живьём | 16.12: OK |
| `unassigned` | `list_incident_custom_fields` | офлайн | 16.12: живой вызов → 404 (нет Incident plugin) |
| `user` | `user_info` | живьём | 16.12: локальный стенд — OK |
| `xray` | `get_xray_trace` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |
| `xray` | `search_xray_traces` | офлайн | офлайн-тесты + selftest 84/84; нужна живая |

## Сводка

- Контрактов: **156** (dmo/plain v2.10.0); реализовано **156/156**, заглушек **0**; доменов: **44** (43 реализованных + `unassigned`; `examples` удалён).
- `ro`: 126/126; `default`: 88; `default-ro`: 68.
- Живьём: **53/156** инструментов, **22/44** домена (prometheus — 10–11.12; волна 16.12 — локальный стенд Grafana 13.3.1 + Prometheus 2.45.3; docs — внешний grafana.com/llms-full.txt; 21.12 — `query_datasource`, `get_query_schema`). Офлайн: 103.
- `render_grafana_app`: живьём на уровне обработчика (capability gate + dispatch `query_prometheus`); App-рендер хостом не проверялся (MCP Apps на стенде нет).
- `save_chart`: живьём create dashboard (Grafana 13.3.1); notebook-путь не проверялся (notebooks API → 403 в OSS).
- `query_datasource` (публичный, v2.10.0): реализован (домен `new_datasource_values`); 0.2-путь `render_grafana_app` использует тот же исполнитель.
- 18.12: офлайн-проверка 0.2 — `test_resources.py`, `test_render_app.py`, `test_save_chart.py`, `test_chart_options.py` → **23 passed**; tools=152. 21.12: те же тесты с контрактами v2.10.0 (tools=156) → **23 passed**; живых изменений нет: 51/156, 20/41.
- Дефекты волны: D-3 (#44, security) — исправлен; D-4 (#45, docs index) — исправлен (порт grafanadocs v1.0.0).
- Не проверялись живьём (нужны бэкенды/плагины): Loki/Tempo/SQL/Graphite/InfluxDB/облачные datasource, Grafana Cloud app-плагины (Incident/OnCall/Asserts), image renderer, notebook, RBAC-роли, provisioning-позитив, plugin install; новые контракты v2.10.0 (`get_query_schema`, OnCall-списки, `query_datasource`) реализованы; `query_datasource`/`get_query_schema` — живьём 21.12, OnCall-списки — офлайн (нет OnCall API на локальном OSS).


## 0.2 / v2.10.0 — новые инструменты (156/156, 44 домена, 21.12.2026)

| Домен | Инструмент | Живьём/офлайн | Результат |
|---|---|---|---|
| `on_call_routing` | `list_oncall_escalation_chains` | офлайн | 21.12: unit+selftest 84/84; live нет: OnCall API отсутствует на локальном OSS |
| `on_call_routing` | `list_oncall_integrations` | офлайн | 21.12: unit+selftest 84/84; live нет: OnCall API отсутствует на локальном OSS |
| `on_call_routing` | `list_oncall_outgoing_webhooks` | офлайн | 21.12: unit+selftest 84/84; live нет: OnCall API отсутствует на локальном OSS |
| `new_datasource_values` | `query_datasource` | живьём | 21.12: локальный стенд Grafana 13.3.1 + Prometheus 2.45.3, `up` → 200, results A (1830 Б) |
| `get_query_schema` | `get_query_schema` | живьём | 21.12: локальный стенд, Prometheus → заметки query-объекта (676 Б); примеры из дашбордов не найдены; source map плагинов не читается |
