## Сводка

- Тег: `v2.10.0`
- Инструментов в Go: полный набор 156, по умолчанию 88
- В порте: 152
- Архив: sha256 `c9ff0e50fa5244639975259cb50ce4d68a5d716dba527f93306b3469aef88a9b`

# Апстрим v2.10.0: сверка с портом

- Инструментов в Go (полный набор): **156**
- Инструментов в порте (dmo): **152**
- Новых в Go: **5**, исчезнувших: **1**
- Расхождений схем: **32**, read/write: **0**

## Новые инструменты

- `get_query_schema`
- `list_oncall_escalation_chains`
- `list_oncall_integrations`
- `list_oncall_outgoing_webhooks`
- `query_datasource`

## Исчезли из Go

- `get_query_examples`

## Расхождения схем

| Инструмент | Поля только в Go | Поля только у нас | Обязательные только в Go | Обязательные только у нас |
|---|---|---|---|---|
| `alerting_routing_write` | datasource_uid, managed_by | — | — | — |
| `alerting_rules_read` | cursor | — | — | — |
| `alerting_rules_write` | evaluation_interval, expression, managed_by, namespace | label_selectors, limit_alerts, matchers, rule_limit, rule_type, search_folder, search_rule_name, states | — | — |
| `alerting_silences_read` | active, filter, group_limit, inhibited, limit_alerts, receiver, silenced | — | — | — |
| `alerting_silences_write` | — | rule_uid | — | — |
| `create_datasource` | — | — | — | name |
| `diff_tempo_traces` | — | — | — | datasourceUid |
| `get_dashboard_panel_queries` | end, start | — | — | — |
| `get_tempo_trace` | end, start | — | — | datasourceUid |
| `list_incidents` | cursor | — | — | — |
| `list_loki_label_names` | — | — | — | datasourceUid |
| `list_loki_label_values` | — | — | — | datasourceUid |
| `list_prometheus_label_names` | — | — | — | datasourceUid |
| `list_prometheus_label_values` | — | — | — | datasourceUid |
| `list_prometheus_metric_metadata` | — | — | — | datasourceUid |
| `list_prometheus_metric_names` | — | — | — | datasourceUid |
| `list_tempo_attribute_names` | end, start | — | — | datasourceUid |
| `list_tempo_attribute_values` | end, start | — | — | datasourceUid |
| `list_users_by_org` | limit, page, query | — | — | — |
| `query_elasticsearch` | fields, format | — | — | — |
| `query_loki_logs` | — | — | — | datasourceUid |
| `query_loki_patterns` | — | — | — | datasourceUid |
| `query_loki_stats` | — | — | — | datasourceUid |
| `query_prometheus` | — | — | — | datasourceUid, endTime |
| `query_prometheus_histogram` | — | — | — | datasourceUid |
| `query_sql` | location | — | — | — |
| `query_tempo_exceptions` | — | — | — | datasourceUid |
| `query_tempo_metrics` | step | — | — | datasourceUid |
| `search_dashboards` | folderPath | — | — | — |
| `search_tempo_traces` | limit, spss | — | — | datasourceUid |
| `update_dashboard` | ref | — | — | — |
| `update_notebook` | operations | — | — | spec |

