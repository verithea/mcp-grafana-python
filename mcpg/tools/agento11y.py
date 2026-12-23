"""Домен SDD ``agento11y`` (7 инструментов) — порт Go ``tools/agento11y*.go``.

Карта Go-источников (тег ``v2.0.2``, HEAD ``ba53f474``): ``tools/agento11y.go``
(+ ``agento11y_agents.go``, ``agento11y_eval_handlers.go``,
``agento11y_eval_collections_handlers.go``, ``agento11y_experiments_handlers.go``,
``agento11y_test_suites_handlers.go``) — ``AddAgento11yTools``:

    * ``manageAgento11yConversations``    → ``/query/conversations`` (+``/search``, ``/{id}``);
    * ``manageAgento11yGenerations``      → ``/query/generations/{id}`` (+``/scores``);
    * ``manageAgento11yAgents``           → ``/query/agents`` (+``/lookup``, ``/versions``,
      ``/version-scores``) — **контракта в снимке SDD нет** (см. ``HANDLERS``);
    * ``manageAgento11yEvaluatorsRead``   → ``/eval/evaluators``, ``/eval/templates*``,
      ``/eval/judge/*``;
    * ``manageAgento11yEvalRulesRead``    → ``/eval/rules``, ``/eval/hook-rules``;
    * ``manageAgento11yEvalCollectionsRead`` → ``/eval/saved-conversations``, ``/eval/collections``;
    * ``manageAgento11yExperimentsRead``  → ``/eval/experiments``, ``/eval/test-case-trials``,
      ``/eval/experiment-facets``;
    * ``manageAgento11yTestSuitesRead``   → ``/eval/test-suites`` (+ версии, тест-кейсы).

Имена MCP-инструментов в коде не дублируются (S-9): обработчик берёт имя из контекста
вызова (``_util.tool_name``, кладёт ``ToolRegistry.call``), привязка — по Go-обработчику.

Прокси-путь: все запросы идут на ``{GRAFANA_URL}/api/plugins/grafana-agento11y-app/resources``
(``agento11yBasePath`` Go), т.е. **на Grafana-хост** — абсолютный URL не нужен,
адрес строится той же точкой ``_util.absolute_request`` (лимит тела и текст ошибки —
общие).

В порте реализован **read-профиль** (``dmo`` объявляет эти инструменты как write —
см. SDD §7.1: в ``ro`` они read, в ``dmo`` write из-за ``--enable-write`` Go;
``access`` в контракте сохраняется как есть). Реализованные операции:

    * conversations: ``list`` / ``search`` / ``get`` (3 из 3);
    * generations: ``get`` / ``scores`` (2 из 2);
    * agents: ``list`` / ``get`` / ``list_versions`` / ``list_version_scores`` (4 из 4);
    * evaluators: ``list_evaluators`` / ``get_evaluator`` / ``list_templates`` /
      ``get_template`` / ``list_template_versions`` / ``list_judge_providers`` /
      ``list_judge_models`` (7 из 11; write-операции ``upsert_evaluator``,
      ``delete_evaluator``, ``fork_template``, ``test_evaluator`` — **не реализованы**,
      см. отчёт пакета: контракт объявляет их в ``dmo``, реализация write — отдельное
      решение Версты);
    * eval rules: ``list_rules`` / ``get_rule`` / ``list_guards`` / ``get_guard`` (4 из 8);
    * eval collections: 6 read-операций (``list_saved_conversations``,
      ``get_saved_conversation``, ``list_collections_for_saved_conversation``,
      ``list_collections``, ``get_collection``, ``list_collection_members``);
    * experiments: 9 read-операций (``list``, ``get``, ``get_report``, ``list_trials``,
      ``list_scores``, ``get_trial``, ``list_trial_scores``, ``list_trial_artifacts``,
      ``list_facets``);
    * test suites: ``list_suites`` / ``get_suite`` / ``list_test_cases`` / ``get_test_case``.

Правила паритета (сверено по исходнику Go):

    * **пагинация курсором**: ``limit`` по умолчанию 50 (``defaultAgento11yPageSize``),
      ``cursor`` уходит только непустым; конверт ``{items, next_cursor?}``
      возвращается как есть (Go отдаёт ``agento11yListResponse``);
    * **курсор и «плавающее» время**: при наличии курсора относительные границы
      (``now-24h``, ``7d``) отвергаются — текст Go дословно (требуются абсолютные
      RFC3339, повторяющие первую страницу);
    * **поиск разговоров**: умолчания ``start=now-24h``/``end=now`` применяются
      ТОЛЬКО без курсора; ``page_size`` по умолчанию 50; тело
      ``{filters, time_range:{from,to}, page_size, cursor}`` (время — RFC3339);
    * **agents**: ``version`` только для ``get`` и только ``sha256:<64 hex>``
      (объявленная версия ``1.4.2`` отвергается с текстом Go); ``agent_name`` —
      различие «не передан» / «явно пустой» (пустая строка = безымянный агент);
      ``list_version_scores`` не принимает пустое имя; окно ``/query/agents`` —
      epoch-**секунды** (``seen_after``/``seen_before``), окно
      ``/query/agents/version-scores`` — RFC3339 (``from``/``to``);
    * **путь строится с экранированием** (``url.PathEscape`` → ``_util.path_escape``),
      ``:fork``/``:publish``/``:cancel``-подобные суффиксы не отдаются наружу;
    * **204 No Content**: тело без содержимого не считается ошибкой формы
      (``_util.empty_body``), Go в этом случае отдаёт нулевое значение;
    * ошибки бэкенда — ``BackendError`` с текстом ``<what> returned status N: …``
      (Go: ``request failed with status %d: %s`` — см. отчёт, отличие текста).

Осознанные отличия от Go (в отчёте пакета):

    * текст ошибки статуса — общий порта (``<what> returned status N: …``), а не
      ``request failed with status %d: %s``: домен не заводит второй формат;
    * ``get_report``: Go обрезает отчёт по ``row_limit`` (50/потолок) и отбрасывает
      поля без ограничения размера; здесь отчёт возвращается **как есть**, обрезка
      по ``row_limit`` не применяется (иначе выдуманная форма ответа) — прямо
      перечислено в отчёте как «не реализовано»;
    * write-операции eval-доменов (upsert/delete/fork/test, create/update/delete
      правил и guard-ов, сохранение разговоров и коллекций, update/cancel
      экспериментов, create/update версий и тест-кейсов) **не реализованы**: в
      контракте они есть, но порт работает read-профилем; вызов такой операции
      получает явный отказ ``ToolError`` с перечнем поддержанных операций.

Имя инструмента в коде не дублируется: привязка — по имени Go-обработчика
(``HANDLERS``, ``contract.go_handler``, тест S-9).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Callable

from ..clients.transport import HttpResponse
from ..core.context import ToolContext
from . import _util
from ._util import ToolError

MODULE = "agento11y"

#: прокси ресурсов приложения Agent Observability (Go ``agento11yBasePath``)
BASE_PATH = "/api/plugins/grafana-agento11y-app/resources"
#: размер страницы по умолчанию (Go ``defaultAgento11yPageSize``)
DEFAULT_PAGE_SIZE = 50
#: форма действующей версии агента (Go ``agento11yEffectiveVersionPattern``)
EFFECTIVE_VERSION_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
#: относительная запись времени (Go ``agento11yRelativeTimeBound``: ``7d``/``30m``/``now…``)
_RELATIVE_TIME_RE = re.compile(r"^(\d+(\.\d+)?(ns|us|ms|s|m|h|d|w|y))+$")


# --- транспорт домена --------------------------------------------------------


def agento11y_url(ctx: ToolContext, path: str) -> str:
    """Абсолютный адрес прокси ресурсов плагина (``{GRAFANA_URL}{BASE_PATH}{path}``)."""
    base = str(getattr(ctx.cfg, "url", "") or "").rstrip("/")
    if not base:
        raise ToolError("failed to create Agent Observability client: GRAFANA_URL не задан")
    return base + BASE_PATH + path


def agento11y_request(ctx: ToolContext, args: dict[str, Any], method: str, path: str,
                      *, params: dict[str, Any] | None = None,
                      json_payload: Any = None,
                      what: str = "Agent Observability request",
                      accept_status: tuple[int, ...] = ()) -> HttpResponse:
    """Запрос к прокси ресурсов плагина через транспорт ядра (одна точка сети).

    ``accept_status`` — коды, которые вызывающий разбирает сам (например 404
    сохранённого разговора: прокси отдаёт ``404 page not found`` текстом).
    """
    clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    return _util.absolute_request(ctx, method, agento11y_url(ctx, path),
                                  params=clean or None, json_payload=json_payload,
                                  args=args, what=what, accept_status=accept_status)


def _json(resp: HttpResponse) -> Any:
    """Тело как JSON; пустое тело (204) → ``None`` — как нулевое значение в Go."""
    if _util.empty_body(resp):
        return None
    return _util.json_body(resp)


# --- время и пагинация -------------------------------------------------------


def is_relative_time(value: Any) -> bool:
    """Относительная граница времени (``now…`` / ``7d`` / ``30m``); число-эпоха — нет."""
    text = str(value or "").strip()
    if not text:
        return False
    if re.fullmatch(r"-?\d+", text):
        return False
    if text.startswith("now"):
        return True
    return bool(_RELATIVE_TIME_RE.match(text))


def page_params(limit: Any, cursor: Any) -> dict[str, Any]:
    """``limit``/``cursor`` списка: ``limit`` всегда явно (Go ``agento11yPageQuery``)."""
    try:
        size = int(limit or 0)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"limit должен быть целым: {limit!r}") from exc
    if size <= 0:
        size = DEFAULT_PAGE_SIZE
    params: dict[str, Any] = {"limit": size}
    cur = str(cursor or "")
    if cur:
        params["cursor"] = cur
    return params


def list_payload(resp: HttpResponse) -> Any:
    """Ответ списка (``{items, next_cursor?}``) как есть; пустое тело → ``{}``."""
    data = _json(resp)
    return {} if data is None else data


def rfc3339(dt: datetime) -> str:
    """Время в RFC3339 (UTC, как ``time.Format(time.RFC3339)`` в Go)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: Any, field: str) -> datetime | None:
    """Граница времени через общий разбор ``_util.parse_time_param``; пусто → ``None``."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return _util.parse_time_param(text, is_end=(field == "end_time"))
    except _util.TimeParseError as exc:
        raise ToolError(f"parsing {field}: {exc}") from exc


def cursor_needs_absolute(cursor: Any, bounds: dict[str, Any]) -> None:
    """Отказ, если с курсором пришла относительная граница (текст Go дословно)."""
    if not str(cursor or ""):
        return
    for name, value in bounds.items():
        if is_relative_time(value):
            raise ToolError(
                f"paginating with a cursor requires repeating the same name_prefix, "
                f"start_time, and end_time from the first page as absolute RFC3339 times: "
                f"{name}={value!r} is relative and drifts between calls, which "
                f"invalidates the cursor")


def require(args: dict[str, Any], field: str, operation: str) -> str:
    """Обязательный строковый аргумент операции (текст Go: ``<field> is required``)."""
    value = args.get(field)
    if value is None or str(value) == "":
        raise ToolError(f"{field} is required for {operation} operation")
    return str(value)


def operation_of(args: dict[str, Any], allowed: tuple[str, ...], tool: str) -> str:
    """Операция из аргумента + отказ с перечнем поддержанных (текст Go-формы)."""
    op = str(args.get("operation") or "").strip()
    if op not in allowed:
        raise ToolError(f"{tool}: unknown operation {op!r}, must be one of: "
                        + ", ".join(allowed))
    return op


# --- conversations / generations ---------------------------------------------


def manage_conversations_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Конверсации Agent Observability: ``list`` / ``search`` / ``get``."""
    tool = _util.tool_name(args)
    op = operation_of(args, ("list", "search", "get"), tool)
    if op == "list":
        resp = agento11y_request(ctx, args, "GET", "/query/conversations",
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list Agent Observability conversations")
        return _util.ok(list_payload(resp), args).to_mcp()
    if op == "get":
        conv_id = require(args, "conversation_id", "get")
        resp = agento11y_request(ctx, args, "GET",
                                 f"/query/conversations/{_util.path_escape(conv_id)}",
                                 what="get Agent Observability conversation")
        return _util.ok(_json(resp), args).to_mcp()
    # search
    limit = page_params(args.get("limit"), None)["limit"]
    cursor = str(args.get("cursor") or "")
    start_raw, end_raw = args.get("start_time"), args.get("end_time")
    if not cursor:
        start_raw = start_raw or "now-24h"
        end_raw = end_raw or "now"
    elif is_relative_time(start_raw) or is_relative_time(end_raw):
        # Go отвергает ОТНОСИТЕЛЬНУЮ границу при курсоре: она пере-разрешается по
        # часам между вызовами и ломает курсор. Абсолютной граница считается, если
        # задана и не относительна; отсутствие границы — не дрейф, а другой запрос
        # (курсор всё равно проверяется сервером).
        drift = "start_time" if is_relative_time(start_raw) else "end_time"
        raise ToolError(
            f"{tool}: paginating with a cursor requires repeating the same start_time, "
            f"end_time, and filters from the first page (use absolute RFC3339 times; "
            f"relative ranges like now-24h drift between calls and invalidate the cursor): "
            f"{drift}={args.get(drift)!r} is relative")
    start = parse_time(start_raw, "start_time")
    end = parse_time(end_raw, "end_time")
    body: dict[str, Any] = {"page_size": limit}
    time_range: dict[str, Any] = {}
    if start is not None:
        time_range["from"] = rfc3339(start)
    if end is not None:
        time_range["to"] = rfc3339(end)
    if time_range:
        body["time_range"] = time_range
    filters = str(args.get("filters") or "")
    if filters:
        body["filters"] = filters
    if cursor:
        body["cursor"] = cursor
    resp = agento11y_request(ctx, args, "POST", "/query/conversations/search",
                             json_payload=body,
                             what="search Agent Observability conversations")
    return _util.ok(list_payload(resp), args).to_mcp()


def manage_generations_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Генерации Agent Observability: ``get`` (полная деталь) / ``scores`` (оценки)."""
    op = operation_of(args, ("get", "scores"), _util.tool_name(args))
    gen_id = require(args, "generation_id", op)
    if op == "get":
        resp = agento11y_request(ctx, args, "GET",
                                 f"/query/generations/{_util.path_escape(gen_id)}",
                                 what="get Agent Observability generation")
        return _util.ok(_json(resp), args).to_mcp()
    resp = agento11y_request(ctx, args, "GET",
                             f"/query/generations/{_util.path_escape(gen_id)}/scores",
                             params=page_params(args.get("limit"), args.get("cursor")),
                             what="list Agent Observability generation scores")
    return _util.ok(list_payload(resp), args).to_mcp()


# --- agents ------------------------------------------------------------------


def manage_agents_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Каталог агентов Agent Observability: ``list`` / ``get`` / ``list_versions`` /
    ``list_version_scores`` (валидация — до сети, как ``validate()`` в Go).

    ВНИМАНИЕ: в снимке контрактов SDD инструмента для этого обработчика нет (см.
    комментарий к ``HANDLERS``); функция готова и не привязана к реестру.
    """
    op = operation_of(args, ("list", "get", "list_versions", "list_version_scores"),
                      _util.tool_name(args))
    version = str(args.get("version") or "")
    if version and op != "get":
        raise ToolError(f"version is only valid for 'get' operation, not {op!r}")
    if version and not EFFECTIVE_VERSION_RE.match(version):
        raise ToolError(
            f'version "{version}" is invalid: it must be an effective version of the form '
            f"'sha256:<64 lowercase hex>' taken from 'list' or 'list_versions'; a declared "
            f"version such as '1.4.2' is not accepted")
    name_given = "agent_name" in args and args.get("agent_name") is not None
    name = str(args.get("agent_name") or "")

    if op == "list":
        cursor_needs_absolute(args.get("cursor"),
                              {"start_time": args.get("start_time"),
                               "end_time": args.get("end_time")})
        params = page_params(args.get("limit"), args.get("cursor"))
        prefix = str(args.get("name_prefix") or "")
        if prefix:
            params["name_prefix"] = prefix
        start = parse_time(args.get("start_time"), "start_time")
        end = parse_time(args.get("end_time"), "end_time")
        if start is not None:  # окно /query/agents — epoch-СЕКУНДЫ
            params["seen_after"] = int(start.timestamp())
        if end is not None:
            params["seen_before"] = int(end.timestamp())
        resp = agento11y_request(ctx, args, "GET", "/query/agents", params=params,
                                 what="list Agent Observability agents")
        return _util.ok(list_payload(resp), args).to_mcp()

    if op in ("get", "list_versions") and not name_given:
        raise ToolError(f"agent_name is required for {op!r} operation (pass an explicitly "
                        f"empty string to select the unnamed agent)")
    if op == "get":
        params = {"name": name}  # ключ ставится всегда: пусто = безымянный агент
        if version:
            params["version"] = version
        resp = agento11y_request(ctx, args, "GET", "/query/agents/lookup", params=params,
                                 what="get Agent Observability agent")
        return _util.ok(_json(resp), args).to_mcp()
    if op == "list_versions":
        params = page_params(args.get("limit"), args.get("cursor"))
        params["name"] = name
        resp = agento11y_request(ctx, args, "GET", "/query/agents/versions", params=params,
                                 what="list Agent Observability agent versions")
        return _util.ok(list_payload(resp), args).to_mcp()

    # list_version_scores
    if not name_given:
        raise ToolError("agent_name is required for 'list_version_scores' operation")
    if not name.strip():
        raise ToolError("agent_name must not be blank for 'list_version_scores' operation: "
                        "the API has no score aggregates for the unnamed agent")
    params = {"name": name}
    start = parse_time(args.get("start_time"), "start_time")
    end = parse_time(args.get("end_time"), "end_time")
    if start is not None:  # окно /version-scores — RFC3339
        params["from"] = rfc3339(start)
    if end is not None:
        params["to"] = rfc3339(end)
    resp = agento11y_request(ctx, args, "GET", "/query/agents/version-scores",
                             params=params,
                             what="list Agent Observability agent version scores")
    return _util.ok(list_payload(resp), args).to_mcp()


# --- evaluators / rules / collections / experiments / suites -----------------


def _op_list(args: dict[str, Any], ops: dict[str, Callable[[], dict[str, Any]]],
             tool: str) -> dict[str, Any]:
    """Диспетчер операций: известная — вызов, известная-но-не-реализованная — отказ."""
    op = operation_of(args, tuple(ops), tool)
    return ops[op]()


def _unsupported(tool: str, op: str) -> ToolError:
    """Отказ для операции, объявленной в контракте, но не реализованной портом."""
    return ToolError(f"{tool}: operation {op!r} не реализована в порте (read-профиль; "
                     f"см. отчёт В4-пакет1 §4)")


def manage_evaluators_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Оцениватели Agent Observability: 7 read-операций каталога."""
    tool = _util.tool_name(args)

    def list_evaluators() -> dict[str, Any]:
        resp = agento11y_request(ctx, args, "GET", "/eval/evaluators",
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list Agent Observability evaluators")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_evaluator() -> dict[str, Any]:
        eid = require(args, "evaluator_id", "get_evaluator")
        resp = agento11y_request(ctx, args, "GET",
                                 f"/eval/evaluators/{_util.path_escape(eid)}",
                                 what="get Agent Observability evaluator")
        return _util.ok(_json(resp), args).to_mcp()

    def list_templates() -> dict[str, Any]:
        params = page_params(args.get("limit"), args.get("cursor"))
        scope = str(args.get("scope") or "")
        if scope:
            params["scope"] = scope
        resp = agento11y_request(ctx, args, "GET", "/eval/templates", params=params,
                                 what="list Agent Observability evaluator templates")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_template() -> dict[str, Any]:
        tid = require(args, "template_id", "get_template")
        resp = agento11y_request(ctx, args, "GET", f"/eval/templates/{_util.path_escape(tid)}",
                                 what="get Agent Observability evaluator template")
        return _util.ok(_json(resp), args).to_mcp()

    def list_template_versions() -> dict[str, Any]:
        tid = require(args, "template_id", "list_template_versions")
        resp = agento11y_request(
            ctx, args, "GET", f"/eval/templates/{_util.path_escape(tid)}/versions",
            params=page_params(args.get("limit"), args.get("cursor")),
            what="list Agent Observability template versions")
        return _util.ok(list_payload(resp), args).to_mcp()

    def list_judge_providers() -> dict[str, Any]:
        resp = agento11y_request(ctx, args, "GET", "/eval/judge/providers",
                                 what="list Agent Observability judge providers")
        return _util.ok(_json(resp), args).to_mcp()

    def list_judge_models() -> dict[str, Any]:
        provider = str(args.get("provider") or "")
        resp = agento11y_request(ctx, args, "GET", "/eval/judge/models",
                                 params={"provider": provider} if provider else None,
                                 what="list Agent Observability judge models")
        return _util.ok(_json(resp), args).to_mcp()

    op = str(args.get("operation") or "").strip()
    writers = ("upsert_evaluator", "delete_evaluator", "fork_template", "test_evaluator")
    if op in writers:
        raise _unsupported(tool, op)
    return _op_list(args, {
        "list_evaluators": list_evaluators,
        "get_evaluator": get_evaluator,
        "list_templates": list_templates,
        "get_template": get_template,
        "list_template_versions": list_template_versions,
        "list_judge_providers": list_judge_providers,
        "list_judge_models": list_judge_models,
    }, tool)


def manage_eval_rules_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Правила и guard-ы eval Agent Observability: ``list_rules`` / ``get_rule`` /
    ``list_guards`` / ``get_guard`` (guard-ы живут в ``/eval/hook-rules``)."""
    tool = _util.tool_name(args)

    def list_rules() -> dict[str, Any]:
        resp = agento11y_request(ctx, args, "GET", "/eval/rules",
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list Agent Observability eval rules")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_rule() -> dict[str, Any]:
        rid = require(args, "rule_id", "get_rule")
        resp = agento11y_request(ctx, args, "GET", f"/eval/rules/{_util.path_escape(rid)}",
                                 what="get Agent Observability eval rule")
        return _util.ok(_json(resp), args).to_mcp()

    def list_guards() -> dict[str, Any]:
        resp = agento11y_request(ctx, args, "GET", "/eval/hook-rules",
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list Agent Observability guards")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_guard() -> dict[str, Any]:
        rid = require(args, "rule_id", "get_guard")
        resp = agento11y_request(ctx, args, "GET",
                                 f"/eval/hook-rules/{_util.path_escape(rid)}",
                                 what="get Agent Observability guard")
        return _util.ok(_json(resp), args).to_mcp()

    op = str(args.get("operation") or "").strip()
    if op in ("create_rule", "update_rule", "delete_rule", "preview_rule",
              "create_guard", "update_guard", "delete_guard"):
        raise _unsupported(tool, op)
    return _op_list(args, {"list_rules": list_rules, "get_rule": get_rule,
                           "list_guards": list_guards, "get_guard": get_guard}, tool)


def manage_eval_collections_handler(args: dict[str, Any],
                                    ctx: ToolContext) -> dict[str, Any]:
    """Коллекции и сохранённые разговоры Agent Observability: 6 read-операций."""
    tool = _util.tool_name(args)

    def list_saved() -> dict[str, Any]:
        params = page_params(args.get("limit"), args.get("cursor"))
        source = str(args.get("source") or "")
        if source:
            params["source"] = source
        resp = agento11y_request(ctx, args, "GET", "/eval/saved-conversations",
                                 params=params,
                                 what="list Agent Observability saved conversations")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_saved() -> dict[str, Any]:
        sid = require(args, "saved_id", "get_saved_conversation")
        path = f"/eval/saved-conversations/{_util.path_escape(sid)}"
        resp = agento11y_request(ctx, args, "GET", path,
                                 what="get Agent Observability saved conversation",
                                 accept_status=(404,))
        if resp.status == 404:
            raw = resp.text()
            if "404 page not found" in raw:
                raise ToolError(f'saved conversation "{sid}" not found: status 404: {raw}')
            raise _util.backend_error(resp, what="get saved conversation")
        return _util.ok(_json(resp), args).to_mcp()

    def collections_of_saved() -> dict[str, Any]:
        sid = require(args, "saved_id", "list_collections_for_saved_conversation")
        resp = agento11y_request(
            ctx, args, "GET",
            f"/eval/saved-conversations/{_util.path_escape(sid)}/collections",
            what="list collections of saved conversation")
        return _util.ok(list_payload(resp), args).to_mcp()

    def list_collections() -> dict[str, Any]:
        resp = agento11y_request(ctx, args, "GET", "/eval/collections",
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list Agent Observability collections")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_collection() -> dict[str, Any]:
        cid = require(args, "collection_id", "get_collection")
        resp = agento11y_request(ctx, args, "GET",
                                 f"/eval/collections/{_util.path_escape(cid)}",
                                 what="get Agent Observability collection")
        return _util.ok(_json(resp), args).to_mcp()

    def list_members() -> dict[str, Any]:
        cid = require(args, "collection_id", "list_collection_members")
        resp = agento11y_request(
            ctx, args, "GET", f"/eval/collections/{_util.path_escape(cid)}/members",
            params=page_params(args.get("limit"), args.get("cursor")),
            what="list collection members")
        return _util.ok(list_payload(resp), args).to_mcp()

    op = str(args.get("operation") or "").strip()
    if op in ("save_conversation", "delete_saved_conversation", "create_collection",
              "update_collection", "delete_collection", "add_collection_members",
              "remove_collection_member"):
        raise _unsupported(tool, op)
    return _op_list(args, {
        "list_saved_conversations": list_saved,
        "get_saved_conversation": get_saved,
        "list_collections_for_saved_conversation": collections_of_saved,
        "list_collections": list_collections,
        "get_collection": get_collection,
        "list_collection_members": list_members,
    }, tool)


EXPERIMENT_OPS = ("list", "get", "get_report", "list_trials", "list_scores", "get_trial",
                  "list_trial_scores", "list_trial_artifacts", "list_facets")


def experiment_query(args: dict[str, Any]) -> dict[str, Any]:
    """Фильтры ``list`` эксперимента: пустые значения не передаются (``setAgento11yParam``).

    ``tag`` — повторяющийся параметр; ``from``/``to``/``completed_from``/``completed_to`` —
    RFC3339 (только заданные).
    """
    params: dict[str, Any] = {}
    for arg_name, query_name in (("suite_id", "suite_id"), ("status", "status"),
                                 ("source", "source"), ("created_by", "created_by"),
                                 ("order", "order")):
        value = str(args.get(arg_name) or "")
        if value:
            params[query_name] = value
    for field in ("from", "to", "completed_from", "completed_to"):
        moment = parse_time(args.get(field), field)
        if moment is not None:
            params[field] = rfc3339(moment)
    return params


def experiment_tags(args: dict[str, Any]) -> list[str]:
    tags = args.get("tag") or []
    if isinstance(tags, str):
        tags = [tags]
    return [str(t) for t in tags if t]


def manage_experiments_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Эксперименты Agent Observability: 9 read-операций (эксперименты, трайлы, оценки)."""
    tool = _util.tool_name(args)

    def exp_path(exp_id: str, suffix: str = "") -> str:
        return f"/eval/experiments/{_util.path_escape(exp_id)}{suffix}"

    def list_experiments() -> dict[str, Any]:
        params = page_params(args.get("limit"), args.get("cursor"))
        params.update(experiment_query(args))
        resp = agento11y_request(ctx, args, "GET", "/eval/experiments", params=params,
                                 what="list Agent Observability experiments")
        data = list_payload(resp)
        tags = experiment_tags(args)
        if isinstance(data, dict) and tags and isinstance(data.get("items"), list):
            # повторяющийся ``tag`` не выражается dict-параметрами: он добавляется
            # тем же запросом отдельной формой (см. _experiments_with_tags)
            return _experiments_with_tags(ctx, args, params, tags)
        return _util.ok(data, args).to_mcp()

    def get_experiment() -> dict[str, Any]:
        eid = require(args, "experiment_id", "get")
        resp = agento11y_request(ctx, args, "GET", exp_path(eid),
                                 what="get Agent Observability experiment")
        return _util.ok(_json(resp), args).to_mcp()

    def get_report() -> dict[str, Any]:
        eid = require(args, "experiment_id", "get_report")
        resp = agento11y_request(ctx, args, "GET", exp_path(eid, "/report"),
                                 what="get Agent Observability experiment report")
        return _util.ok(_json(resp), args).to_mcp()

    def list_trials() -> dict[str, Any]:
        eid = require(args, "experiment_id", "list_trials")
        resp = agento11y_request(ctx, args, "GET", exp_path(eid, "/trials"),
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list experiment trials")
        return _util.ok(list_payload(resp), args).to_mcp()

    def list_scores() -> dict[str, Any]:
        eid = require(args, "experiment_id", "list_scores")
        resp = agento11y_request(ctx, args, "GET", exp_path(eid, "/scores"),
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list experiment scores")
        return _util.ok(list_payload(resp), args).to_mcp()

    def trial_path(trial_id: str, suffix: str = "") -> str:
        return f"/eval/test-case-trials/{_util.path_escape(trial_id)}{suffix}"

    def get_trial() -> dict[str, Any]:
        tid = require(args, "trial_id", "get_trial")
        resp = agento11y_request(ctx, args, "GET", trial_path(tid),
                                 what="get experiment trial")
        return _util.ok(_json(resp), args).to_mcp()

    def list_trial_scores() -> dict[str, Any]:
        tid = require(args, "trial_id", "list_trial_scores")
        resp = agento11y_request(ctx, args, "GET", trial_path(tid, "/scores"),
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list trial scores")
        return _util.ok(list_payload(resp), args).to_mcp()

    def list_trial_artifacts() -> dict[str, Any]:
        tid = require(args, "trial_id", "list_trial_artifacts")
        resp = agento11y_request(ctx, args, "GET", trial_path(tid, "/artifacts"),
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list trial artifacts")
        return _util.ok(list_payload(resp), args).to_mcp()

    def list_facets() -> dict[str, Any]:
        params: dict[str, Any] = {}
        source = str(args.get("source") or "")
        if source:
            params["source"] = source
        for field in ("from", "to"):
            moment = parse_time(args.get(field), field)
            if moment is not None:
                params[field] = rfc3339(moment)
        resp = agento11y_request(ctx, args, "GET", "/eval/experiment-facets", params=params,
                                 what="list experiment facets")
        return _util.ok(_json(resp), args).to_mcp()

    op = str(args.get("operation") or "").strip()
    if op in ("update", "cancel"):
        raise _unsupported(tool, op)
    return _op_list(args, {
        "list": list_experiments,
        "get": get_experiment,
        "get_report": get_report,
        "list_trials": list_trials,
        "list_scores": list_scores,
        "get_trial": get_trial,
        "list_trial_scores": list_trial_scores,
        "list_trial_artifacts": list_trial_artifacts,
        "list_facets": list_facets,
    }, tool)


def _experiments_with_tags(ctx: ToolContext, args: dict[str, Any], params: dict[str, Any],
                           tags: list[str]) -> dict[str, Any]:
    """``list`` эксперимента с повторяющимся ``tag`` (параметр передаётся списком пар).

    Отдельная функция нужна потому, что ``list`` без тегов идёт обычным словарём
    параметров, а теги — повторами ключа ``tag`` (Go ``query.Add``).
    """
    from urllib.parse import urlencode

    query = urlencode(list(params.items()) + [("tag", t) for t in tags], doseq=True)
    url = agento11y_url(ctx, "/eval/experiments") + ("?" + query if query else "")
    resp = _util.absolute_request(ctx, "GET", url, args=args,
                                  what="list Agent Observability experiments")
    return _util.ok(list_payload(resp), args).to_mcp()


def manage_test_suites_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Наборы тестов Agent Observability: ``list_suites`` / ``get_suite`` /
    ``list_test_cases`` / ``get_test_case`` (тест-кейс живёт в версии набора)."""
    tool = _util.tool_name(args)

    def suite_path(suite_id: str, tail: str = "") -> str:
        return f"/eval/test-suites/{_util.path_escape(suite_id)}{tail}"

    def cases_path(suite_id: str, version: str, tail: str = "") -> str:
        return suite_path(suite_id,
                          f"/versions/{_util.path_escape(version)}/test-cases{tail}")

    def list_suites() -> dict[str, Any]:
        resp = agento11y_request(ctx, args, "GET", "/eval/test-suites",
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list Agent Observability test suites")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_suite() -> dict[str, Any]:
        sid = require(args, "suite_id", "get_suite")
        resp = agento11y_request(ctx, args, "GET", suite_path(sid),
                                 what="get Agent Observability test suite")
        return _util.ok(_json(resp), args).to_mcp()

    def list_test_cases() -> dict[str, Any]:
        sid = require(args, "suite_id", "list_test_cases")
        version = require(args, "version", "list_test_cases")
        resp = agento11y_request(ctx, args, "GET", cases_path(sid, version),
                                 params=page_params(args.get("limit"), args.get("cursor")),
                                 what="list Agent Observability test cases")
        return _util.ok(list_payload(resp), args).to_mcp()

    def get_test_case() -> dict[str, Any]:
        sid = require(args, "suite_id", "get_test_case")
        version = require(args, "version", "get_test_case")
        case_id = require(args, "test_case_id", "get_test_case")
        resp = agento11y_request(ctx, args, "GET",
                                 cases_path(sid, version, f"/{_util.path_escape(case_id)}"),
                                 what="get Agent Observability test case")
        return _util.ok(_json(resp), args).to_mcp()

    op = str(args.get("operation") or "").strip()
    if op in ("create_suite", "update_suite", "create_draft_version", "publish_version",
              "upsert_test_case", "delete_test_case"):
        raise _unsupported(tool, op)
    return _op_list(args, {"list_suites": list_suites, "get_suite": get_suite,
                           "list_test_cases": list_test_cases,
                           "get_test_case": get_test_case}, tool)


#: ключи привязки — имена Go-обработчиков из контрактов SDD (read-варианты, как в
#: снимке оракула профиля ro; в dmo Go регистрирует write-варианты тех же
#: инструментов — см. отчёт, расхождение контракта и реализации).
#:
#: ``manageAgento11yAgents`` подключён после появления контракта в снимке v2.7.0.
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "manageAgento11yConversations": manage_conversations_handler,
    "manageAgento11yGenerations": manage_generations_handler,
    "manageAgento11yEvaluatorsRead": manage_evaluators_handler,
    "manageAgento11yEvalRulesRead": manage_eval_rules_handler,
    "manageAgento11yEvalCollectionsRead": manage_eval_collections_handler,
    "manageAgento11yExperimentsRead": manage_experiments_handler,
    "manageAgento11yTestSuitesRead": manage_test_suites_handler,
    "manageAgento11yAgents": manage_agents_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
