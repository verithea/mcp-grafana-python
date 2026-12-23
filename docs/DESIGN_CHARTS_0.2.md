# Дизайн 0.2: MCP resources и core panels для render_grafana_app / save_chart

**Issue:** #37. **Статус:** дизайн, без кода бизнес-логики. **Дата:** 2026-12-11.
**Цель:** закрыть последние 2 заглушки (`render_grafana_app`, `save_chart`) и довести покрытие до 152/152.

## 0. Контекст и что уже есть

| Компонент | Сейчас в порте | Чего нет |
|---|---|---|
| MCP-протокол | `initialize`, `ping`, `tools/list`, `tools/call`; stdio JSON-RPC (`mcpg/server.py`) | `resources/*`, capability `resources`, клиентские capabilities |
| UI-ресурс | — | `app.html` (1,37 МБ), `viz-renderer.js` (3,88 МБ), hash/manifest, `_meta.ui.resourceUri` |
| `render_grafana_app` | контракт есть, обработчик-заглушка | источник `query_datasource`, вызов источника, UI-result |
| `save_chart` | контракт есть, обработчик-заглушка | `core-panels.json`, `constants.json`, core-panel builder, запись dashboard/notebook |
| `get_chart_options` | реализован, читает `mcpg/data/chart-options.json` | — |
| `viz-contract` | данные `chart-types.json`, `pick.json`, `chart-options.json` | `core-panels.json`, `constants.json` (модуль `github.com/grafana/viz-contract v1.25.0`) |

Границы: новые данные — только из `viz-contract v1.25.0`; контракты инструментов не меняем, кроме отдельно оговорённого внутреннего `query_datasource`.

---

## 1. MCP resources

### 1.1. Методы и capability

`initialize` добавляет в `capabilities`:

- `resources: {listChanged: false, subscribe: false}` — сервер отдаёт статические ресурсы, подписка не нужна.
- `extensions: {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}` — объявление MCP Apps (по спецификации расширения; клиент присылает своё в `initialize.params.capabilities.extensions`).

`resources/list`:

- параметры: `cursor` (необязательный; пагинация не нужна, но поле принимаем и игнорируем/возвращаем без `nextCursor`);
- результат: `{"resources": [{"uri", "name", "title", "description", "mimeType", "size", "_meta"}]}`;
- ресурсы: `ui://grafana/app.html` (MIME `text/html;profile=mcp-app`), `ui://grafana/viz-renderer-<hash16>.js` (`text/javascript`, `annotations.audience=["user"]`, `_meta.ui.csp`), опционально `ui://mcp-grafana/panel-viewer.html`.

`resources/read`:

- параметры: `{"uri": "..."}`;
- результат: `{"contents": [{"uri", "mimeType", "text", "_meta"}]}`;
- неизвестный URI → JSON-RPC error `-32602` с текстом `unknown resource: <uri>`;
- для renderer — `cacheable: {ttlMs: 604800000, cacheScope: "public"}`, URI содержит hash содержимого;
- тело — `str`; для больших файлов лимит на ответ не вводим, но проверяем размер при загрузке пакета.

### 1.2. Как это ложится на `McpServer`

- Новый модуль `mcpg/resources/`:
  - `ResourceRegistry`: `register(uri, loader, meta)`, `list()`, `read(uri)`;
  - `ui.py`: константы URI, загрузка `app.html`/`viz-renderer.js` из `mcpg/data/ui/` через `importlib.resources` (не читать ФС в рантайме), hash и manifest;
  - `server.py`: хранить `client_capabilities` из `initialize`, методы `resources_list`/`resources_read`, capability в `initialize`.
- Ресурсы не зависят от профиля (`dmo`/`ro`/`default`): они статичны и доступны всем; профили фильтруют только инструменты.
- В stdio-режиме ресурсы идут теми же JSON-RPC строками; отдельного HTTP не добавляем.

### 1.3. UI-ресурс и контракт `render_grafana_app`

- Константы: `GRAFANA_APP_URI = "ui://grafana/app.html"`, `VIZ_RENDERER_URI = "ui://grafana/viz-renderer-<hash16>.js"`, MIME `text/html;profile=mcp-app`.
- В `tools/list` у `render_grafana_app` появляется `_meta.ui.resourceUri = GRAFANA_APP_URI` (поле `_meta` добавляется в `Tool.public()`; контракт SDD не меняется — это транспортная мета).
- `render_grafana_app`:
  - параметры `toolName`, `arguments` (уже в контракте);
  - проверка клиентской capability `io.modelcontextprotocol/ui` (сохранена из `initialize`); без неё — tool error «client does not display MCP Apps»;
  - источник — внутренний `query_datasource` (не публичный инструмент) и/или явный список включённых query-инструментов; для 0.2 достаточно `query_datasource`;
  - вызов источника через внутренний реестр (не через сеть), structuredContent → text-строка «Sent the … result …», notes;
  - результат содержит UI-мету; сам HTML отдаётся только через `resources/read`.
- `query_datasource`: чтобы не менять публичный tools/list (152) и профили, вводим **внутренний** инструмент без контракта в снимке (аналог Go `AddAppTool` sources): регистрируется в отдельном реестре, доступен только `render_grafana_app`, не попадает в `tools/list`/selftest-числа. Если приёмка потребует публичности — отдельное решение и +1 контракт/профили.

### 1.4. Пакет данных

- `mcpg/data/ui/app.html` — из `ui/mcp-apps/dist/app.html` (1,37 МБ);
- `.../viz-renderer.js` + `viz-renderer.hash` + `renderer.manifest.json` — из того же dist (3,88 МБ);
- `.../chart-options.json` уже есть; `core-panels.json` и `constants.json` — см. §2;
- Бандл/wheel вырастет на ~5,3 МБ; ресурсы — package data, не код.

---

## 2. Core panels для `save_chart`

### 2.1. Проверка `internal/` и источник core panels

Проверено по локальной копии апстрима `mcp-grafana-2.7.0`:

- каталог `internal/` содержит только `internal/datasource/` (ByUID/fallback) и `internal/linter/` (JSON Schema/OpenAPI линтеры);
- **`internal/vizcontract/` и `core-panels.json` в исходнике отсутствуют**: core-панели приходят из внешнего модуля `github.com/grafana/viz-contract v1.25.0` через `vizcontract.Registry()`, файлы `core-panels.json`, `constants.json`, `chart-types.json`, `pick.json`, `chart-options.json`;
- `internal/datasource` портировать не нужно: в порте уже есть `_util.datasource`/`_util.grafana_request`;
- линтеры `internal/linter` относятся к CI Go-репозитория и в Python-порт не входят.

Поэтому «портировать из internal» в буквальном смысле нечего: портируем **потребителей** registry (`tools/save_chart_core.go` и т.д.) и **вендорим данные** viz-contract v1.25.0. Если приёмка требует именно `internal/`-путь, это ошибка в постановке: данных там нет, есть внешний модуль.

### 2.2. Что портировать из Go

| Go-файл | Строк | Что берём | Python-модуль |
|---|---:|---|---|
| `tools/save_chart_core.go` | 245 | `coreSavePanel`, `coreRowByName`, `deepCopy`, версия core | `mcpg/charts/core_panel.py` |
| `tools/save_chart.go` | 572 | `saveChart`, `checkSaveArgs`, запись в dashboard (create/update), conflict/forbidden/not-found, result | `mcpg/charts/save_chart.py` |
| `tools/save_chart_notebook.go` | 127 | сохранение в notebook (append panel) | `mcpg/charts/save_chart_notebook.py` |
| `tools/viz_contract.go` | 326 | `vizChart`, `chartOption`, `readOptions`, `setPath`, `chartOptionByPath`; проверка options | `mcpg/charts/viz_contract.py` (переиспользовать данные из `mcpg/data/`) |
| `tools/rendering.go` | 530 | только `query_datasource`-часть, нужная App/save (не весь рендер) | `mcpg/charts/query_datasource.py` |
| `tools/app.go` | 214 | `render_grafana_app` handler, `appText`, capability gate | `mcpg/tools/app.py` |

Не портируем: `tools/rendering.go` image renderer, `panel-viewer` (вне 0.2), HTTP MCP Apps.

### 2.3. Данные

Нужны файлы registry `github.com/grafana/viz-contract v1.25.0`:

- `core-panels.json` — соответствие chart → core panel + options + fieldOptions;
- `constants.json` — `coreVersion` (минимум Grafana для сохранённой панели);
- `chart-types.json`, `pick.json`, `chart-options.json` — уже в `mcpg/data/`, сверить версию/хеш с v1.25.0.

Кладём в `mcpg/data/viz/` (или `mcpg/data/core-panels.json` + `constants.json`), с `SOURCE.md`: модуль, версия, sha256 файлов, дата. Обновление — отдельным PR с пересчётом хешей и прогоном тестов.

### 2.4. Поведение `save_chart` (кратко)

1. Проверить target: ровно один из `dashboardUid` / `title` (+`folderUid`) / `notebookUid` / `notebookTitle`; `title` — непустой, не белый шум.
2. Проверить chart: `type` из registry, `core-panels` имеет панель; options/fieldConfig — только пути из `chart-options.json`; иначе tool error с перечнем проблем.
3. Проверить версию Grafana (`/api/health` или frontend settings) ≥ `coreVersion`; неизвестная версия — отказ.
4. Собрать core panel (type/pluginVersion/options/fieldConfig.defaults/overrides/title); dropped options вернуть в `dropped`.
5. Dashboard: GET `/api/dashboards/uid/<uid>`, добавить панель в конец (grid 12×8, id=max+1), POST `/api/dashboards/db` с `overwrite:true`, `message`; конфликт версии → `save-conflict`.
6. Новая панель в новом dashboard: POST с `dashboard{title,panels,schemaVersion:41,...}`, `folderUid`.
7. Notebook: GET notebook, добавить markdown/panel? — по Go `save_chart_notebook`; POST/PATCH notebook; конфликт → `save-notebook-conflict`.
8. Возврат `{dashboard|notebook, panel:{id,type}, dropped}`.

---

## 3. Изменения контрактов, снапшотов и профилей

| Что | Изменение | Почему |
|---|---|---|
| `contracts_schema.json` | **без изменений** для `render_grafana_app`/`save_chart` | схемы уже есть |
| `query_datasource` | **внутренний** инструмент, не в контрактах/снимке | не менять 152 и профили; публичность — отдельным решением |
| `tools_oracle_*.json` | без изменений | число публичных инструментов не меняется |
| профили | без изменений; оба инструмента уже в `dmo`/`plain`, `save_chart` — write (вне `ro`) | ro-фильтр по обработчику |
| `mcpg/data/` | + `ui/` (app.html, viz-renderer.js, hash, manifest), + `viz/core-panels.json`, `constants.json` | новые данные |
| `expected_implemented.json` | + `rendering` (save_chart) и новый модуль `app`/`charts` | домены станут 42/42 |
| README/CHANGELOG | 152/152, 42/42 после реализации | факт |

Если приёмка решит сделать `query_datasource` публичным: +1 контракт, +1 имя в oracle `dmo`/`plain`/`default`? — это отдельный PR с пересчётом 152→153 и согласованием.

---

## 4. Тест-план

### 4.1. Офлайн (unit/selftest)

**Resources:**
- `initialize` отдаёт `capabilities.resources` и UI-extension; без клиентской capability `render_grafana_app` возвращает tool error.
- `resources/list` содержит 2–3 URI, корректные MIME/size/audience.
- `resources/read` отдаёт точный текст app.html/renderer, повторный read стабилен, hash в URI совпадает с sha256 файла (16 hex).
- неизвестный URI → `-32602`; `resources/read` до `initialize` — по протоколу (ошибка/пусто, зафиксировать).
- размер ресурса не режется; проверка, что app.html содержит ожидаемый marker, renderer — `renderer.manifest.json` chartOptionsSha256.

**render_grafana_app:**
- tool meta `_meta.ui.resourceUri == ui://grafana/app.html` в `tools/list`.
- с capability: вызов `query_datasource` с аргументами, structuredContent, текст/notes; без capability — отказ.
- неизвестный `toolName` → ошибка; `orgId` внутри `arguments` → ошибка.
- schema-on-request (пустые аргументы для `query_datasource`) — возвращает схему, не выполняет запрос.

**save_chart:**
- chart без core panel → отказ с перечнем доступных;
- options вне `chart-options.json` → invalid, без записи;
- target: 0/2 target-полей → ошибка; title/folder правила;
- dashboard GET→POST: панель добавлена, grid 12×8, id, pluginVersion=coreVersion, options/fieldConfig перенесены, dropped корректен;
- новый dashboard: folderUid, schemaVersion 41, panels;
- conflict 409/412 → `save-conflict`; 403 → `save-forbidden`; 404 → `save-not-found`;
- notebook: append, конфликт → `save-notebook-conflict`;
- Grafana версия < coreVersion/неизвестна → отказ;
- мутанты: убрать проверку core panel/options/version/conflict — тесты падают.

**selftest:** 152/152, домены 42/42, `ro` без `save_chart`, `default` не меняется.

### 4.2. Стенд (что проверяемо)

- Ресурсы: MCP-клиент (stdio) делает `initialize` → `resources/list` → `resources/read`; проверяем, что HTML/JS приходят целиком и хост рисует App (если хост поддерживает MCP Apps).
- `render_grafana_app`: на стенде с Grafana Apps — показать панель/график; без Apps — только отказ/текст.
- `save_chart`: реальный dashboard (тестовый), панель появляется, открывается в Grafana, версия Grafana ≥ coreVersion; conflict — двумя клиентами; notebook — если включён.
- Живых проверок render/save в 0.2 может не быть: на стенде нет Grafana Apps; фиксируем как «офлайн + protocol-level», отдельно — save_chart на тестовом dashboard.

---

## 5. Риски и оценка

| Риск | Вероятность | Влияние | Митигация |
|---|---|---|---|
| Большой бандл (+5,3 МБ) | высокая | среднее | package data, не код; при необходимости — отдельный optional-пакет/ленивая загрузка |
| Расхождение версий viz-contract/app.html | средняя | высокое | пин v1.25.0, sha256, manifest, тест hash; обновление отдельным PR |
| Неточная реализация MCP resources | средняя | высокое | protocol-level тесты JSON-RPC, сверка с Go `ui_grafana.go` |
| `query_datasource` внутренний vs публичный | средняя | среднее | скрытый реестр, не менять 152; решение о публичности — отдельно |
| save_chart конфликты/версии Grafana | средняя | высокое | ETag/version, коды conflict/forbidden/not-found, тесты мутантов |
| Лицензия/происхождение core-panels.json | низкая | среднее | `SOURCE.md`, версия/хеш, тот же модуль, что chart-types |
| Живой стенд без Apps | высокая | низкое | protocol-level + save_chart на dashboard; live Apps — отдельная задача |

**Оценка (файлы/часы, без приёмки):**

| Пакет | Файлы | Строк (код+тесты) | Часы |
|---|---:|---:|---:|
| Resources + UI data | 5–6 | 500–700 | 10–14 |
| render_grafana_app + внутренний query_datasource | 4–5 | 600–800 | 16–22 |
| save_chart core + dashboard/notebook | 5–6 | 900–1200 | 24–32 |
| Данные viz-contract + SOURCE/тесты hash | 4 | 100–150 | 4–6 |
| selftest/README/CHANGELOG | 3 | 50–100 | 3–4 |
| **Итого** | **15–18** | **2150–2950** | **57–78 ч (7–10 раб. дней)** |

**Порядок PR (после приёмки дизайна):**
1. Resources-инфраструктура + app.html/renderer + protocol-тесты (без инструментов).
2. save_chart: core-panels/constants + core panel builder + dashboard (без notebook).
3. save_chart notebook + конфликты/версии.
4. render_grafana_app + внутренний query_datasource, tool meta, capability gate.
5. Финальный selftest 152/152, README/CHANGELOG, матрица.

**Критерий готовности:** 152/152, 42/42, selftest 84/84 (числа обновятся), unit-тесты доменов, ресурсы отдаются protocol-level; живые Apps — по возможности стенда.
