# Апстрим v2.7.0 — что изменилось и что делать порту

**Дата сверки:** 2026-12-10. **Источник:** исходники и CHANGELOG `grafana/mcp-grafana`
v2.7.0 + инвентарь `tools/list` бинарника релиза. **База порта:** контракты из
коммита `ba53f47` (2026-10-20, эпоха v2.3.0).

## Числа

| Показатель | Значение |
|---|---|
| Инструментов в Go v2.7.0, полный набор | **152** |
| Инструментов в Go по умолчанию (без `--enabled-tools`) | **83** |
| Инструментов в порте (dmo) | 119 |
| Новых инструментов в апстриме | **33** |
| Исчезнувших | 0 |
| Расхождений схем у общих инструментов | **16** |
| Расхождений read/write | 0 |

Важно: 119 инструментов порта — это **все** инструменты эпохи v2.3.0. Апстрим
по умолчанию отдаёт только 83: часть категорий включается флагами
(`--enabled-tools`, `--disable-*`). Порт по умолчанию отдаёт 119 — это
поведенческое расхождение для клиентов, которые заменят Go на Python.

## 33 новых инструмента по группам

| Группа | Кол-во | Инструменты | Версия |
|---|---|---|---|
| Notebooks (Grafana 13.3 preview) | 7 | `list_notebooks`, `search_notebooks`, `get_notebook_by_uid`, `render_notebook_pdf`, `create_notebook`, `update_notebook`, `delete_notebook` | 2.4.0 |
| Error Tracking | 8 | `error_tracking_{projects,errors,heatmaps,sourcemaps}_{read,write}` | 2.6.0 |
| Database Observability (`dbo11y`) | 6 | `list_dbo11y_instances`, `get_dbo11y_instance`, `get_dbo11y_instance_detail`, `list_dbo11y_top_queries`, `get_dbo11y_query_detail`, `list_dbo11y_recommendations` | 2.5.0 |
| Azure Monitor | 3 | `query_azure_log_analytics`, `query_azure_monitor_metrics`, `query_azure_resource_graph` | 2.4.0 / 2.5.0 |
| AWS X-Ray | 2 | `search_xray_traces`, `get_xray_trace` | 2.4.0 |
| CloudWatch Logs | 3 | `list_cloudwatch_log_groups`, `list_cloudwatch_log_group_fields`, `query_cloudwatch_logs` | 2.4.0 |
| Charts / MCP Apps (`dsquery`) | 3 | `render_grafana_app`, `save_chart`, `get_chart_options` | 2.4.0–2.7.0 |
| Tempo | 1 | `query_tempo_exceptions` | 2.5.0 |

Все группы, кроме Tempo-исключений, — **opt-in** категории апстрима: по умолчанию
они не отдаются клиенту, включаются флагами.

## 16 расхождений схем (общие инструменты)

Наиболее значимые:

| Инструмент | Что изменилось в Go | Следствие для порта |
|---|---|---|
| `query_prometheus` | `endTime` больше **не обязателен** (2.5.0: по умолчанию «сейчас») | наш контракт требует `endTime` — клиент получит ошибку там, где Go работает |
| `create_datasource` | обязательные поля различаются | проверить форму создания |
| `alerting_rules_write` | добавлены `namespace`, `managed_by`, `evaluation_interval`, `expression`; у нас лишние `matchers`, `states`, `limit_alerts` и др. | контракт отстал от Go |
| `alerting_rules_read` | добавлен `cursor` (постраничность) | новые возможности пагинации |
| `alerting_routing_write` | добавлены `datasource_uid`, `managed_by` | — |
| `get_dashboard_panel_queries` | добавлены `start`, `end` | диапазон запроса панели |
| `update_dashboard` | добавлен `ref` (Git Sync review-ветка) | — |
| `search_dashboards` | добавлен `folderPath` | — |
| `list_users_by_org` | добавлены `limit`, `page`, `query` | — |
| `query_elasticsearch` | добавлены `fields`, `format` | — |
| `query_sql` | добавлен `location` | — |
| `search_tempo_traces` | добавлены `limit`, `spss` | — |
| Tempo-инструменты (`get_tempo_trace`, `list_tempo_attribute_*`) | добавлены `start`, `end` | — |

Полный машинный список — `pipeline/reports/upstream-v2.7.0.md` (раздел «Расхождения схем»).

## Поведенческие изменения, которые схема не ловит

Из CHANGELOG 2.4.0–2.7.0, затрагивают наши реализованные инструменты:

- `query_prometheus`: пустой результат получает подсказки причины (`hints.reason`,
  2.4.0); instant-запрос открывается в Grafana на исходном времени вычисления (2.6.0);
  округление конца диапазона как в Grafana (2.6.0).
- `get_dashboard_panel_queries`: `legendFormat` в ответе; форматы переменных
  (`singlequote`, `csv`, `pipe`, `regex` и др.) как в Grafana (2.5.0).
- Алертинг: постраничный обход правил до заполнения лимита (2.4.0), строковые
  матчеры в routing, contact points из Mimir/Alertmanager (2.4.0).
- `get_assertions` требует `startTime`/`endTime`; `create_incident` — `title`,
  `severity`, `roomPrefix` (2.5.0).
- Безопасность: экранирование пользовательских идентификаторов как одного сегмента
  пути, запрет `.`/`..` (2.5.0); повторы при 429/503 с `Retry-After` (2.4.0).
- Диапазоны «только с концом» считаются от конца, а не от «сейчас» (2.4.0).

## Вывод: изменения нужны

1. **Схемы и поведение существующих 119** — обязательны: `query_prometheus`
   (`endTime`), подсказки пустого результата, форматы переменных дашборда,
   постраничность алертинга, требования `get_assertions`/`create_incident`,
   экранирование путей. Это не «новые фичи», а паритет.
2. **Профиль `default`** — привести набор по умолчанию к апстримным 83, иначе
   клиент, заменяющий Go на Python, увидит другой список.
3. **33 новых инструмента** — по спросу. Приоритет: notebooks (есть в Grafana
   13.3), charts/`dsquery` (в апстриме включены по умолчанию с 2.6.0), затем
   error tracking, dbo11y, Azure, X-Ray, CloudWatch Logs.
4. **Заглушки, а не догадки** — для новых инструментов сначала контракт из Go,
   затем поведение по живому примеру.

## Что это значит для конвейера

Стадия 1 (обнаружение и отчёт) работает на этом релизе: 33 новых, 16 схем.
Стадия 3 (автогенерация контрактов) требует сначала убрать зашитые числа
119/99/20/82 из `selftest_product.py` — иначе добавление контрактов ломает
приёмку, а не проверяет её.
