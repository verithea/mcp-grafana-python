# Живой smoke Python-порта против рабочей Grafana (read-only)

**Дата:** 2026-12-10 · **Grafana:** 13.3.1 (локальный стенд, `:3000`) · **Датасорс:** VictoriaMetrics (Prometheus)
**Профиль:** `--profile ro` · **Вызовы:** только чтение, изменяющих вызовов не было.

## Что подтверждено

| Проверка | Результат |
|---|---|
| `--profile ro --list-tools` | **99** инструментов, сборка не падает |
| `--disable-write --list-tools` | **99** инструментов |
| `--profile dmo/plain --list-tools` | 119 |
| `stdio` MCP: initialize + tools/list | 99 инструментов, протокол отвечает |
| `list_datasources` | OK: 1 datasource (VictoriaMetrics) |
| `search_dashboards` | OK: 19 дашбордов |
| `get_dashboard_by_uid` (infra-hosts) | OK: полный JSON дашборда, 7054 Б |
| `check_datasources_health` | OK: VictoriaMetrics — «Successfully queried» |
| `list_prometheus_metric_names` | OK: список метрик |
| `list_prometheus_label_values` без фильтра | OK: 13 значений `job` |

Вывод: порт действительно работает с живой Grafana по HTTP и stdio-MCP; профиль `ro`
собирается и отдаёт 99 инструментов.

**Важно:** этим замером снимаются два пункта октябрьского ревью пакета 3:
F-1 (ro не собирается) и F-2 (профиль не подключён к CLI/реестру) — в пакете
от 10.12 они закрыты. F-3 (`_meta`) тоже закрыт: в `_util` есть `with_meta`.
Пункт F-4 остаётся по существу: 7 инструментов, объявленных в `dmo` как write,
в `ro` объявлены read (у всех есть `profileVariants.ro`), но семантика их
обработчиков в `ro` не проверена.

## Дефекты, найденные живым прогоном

### D-1 (существенно). POST-форма Prometheus отправляется как JSON → запросы падают или молча игнорируют фильтр

`PromBackend.form()` кладёт параметры в `json_payload`, транспорт отправляет
`Content-Type: application/json`. Prometheus-совместимый datasource читает
параметры из формы/строки запроса, поэтому:

- `query_prometheus` (instant): **ошибка** `400 missing 'query' arg`;
- `query_prometheus` (range) и `query_prometheus_histogram`: тот же класс;
- `list_prometheus_label_values` с `matches`: **молча возвращает нефильтрованный
  список**. Замер: фильтр `job=gitea` → вернулись все 13 значений `job`.
  Это хуже ошибки: ответ выглядит успешным и содержит неверные данные.

Проверка вручную: тот же запрос формой (`--data-urlencode`) даёт `["gitea"]`,
JSON-телом — все 13 значений.

### D-2 (существенно). `list_prometheus_label_names` ходит по неверному пути

Обработчик вызывает `label_values(label="")`, путь получается
`/api/v1/label//values` → `403 the requested resource path is not supported`.
Нужен `/api/v1/labels` (Go `LabelNames`).

## Ограничения прогона

- Один datasource (Prometheus). Loki, Tempo, SQL, Incidents, OnCall не проверялись —
  их в этом Grafana нет.
- Write-инструменты не вызывались.
- Go-сервер 2.7.0 для сравнения в этом прогоне не поднимался.

Команда воспроизведения: `python3 verification/smoke_mcpg.py` (пароль — из файла
`GRAFANA_PASSWORD_FILE`, по умолчанию `~/.config/mcpg/grafana.password`, или `GRAFANA_PASSWORD`).

## Повторный прогон на тестовом стенде (c-grafana-test)

**Стенд:** отдельный тестовый контейнер, Grafana 13.3.1, своя БД, один datasource
`promtest` → локальный Prometheus 2.45.3 (self-scrape). Прокси `:3300`.

| Вызов | Результат |
|---|---|
| `list_datasources` | OK |
| `search_dashboards` | OK (пусто — чистая БД) |
| `check_datasources_health` | OK |
| `list_prometheus_metric_names` | **405 Method Not Allowed** |
| `list_prometheus_label_values` | **405 Method Not Allowed** |
| `list_prometheus_label_names` | **403** (D-2) |
| `query_prometheus` | **400** `parse error: no expression found in input` |

Вывод: на настоящем Prometheus дефект D-1 проявляется жёстче, чем на
VictoriaMetrics: там `label_values` «молча отвечал без фильтра», здесь — 405/400.
То есть JSON-тело вместо формы ломает все POST-вызовы Prometheus API; на
VictoriaMetrics часть из них маскировалась.

Стенд воспроизводит дефекты и годится как изолированная площадка для приёмки
исправлений.
