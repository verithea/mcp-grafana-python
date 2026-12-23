"""Общий модуль реализаций доменов (В1-6 / З-2): регистрация, HTTP к Grafana, ошибки.

Назначение (постановка З-2, п.1): один раз инкапсулировать то, что иначе
повторялось бы в каждом домене:

    * **обёртка регистрации** — ``register_impls`` / ``_impl``: модуль домена
      объявляет таблицу ``HANDLERS = {<Go-обработчик>: <функция>}``, обёртка сама
      проходит по контрактам своего модуля и вызывает
      ``registry.register_from_spec(name, handler, module, implemented=True)``.
      Имя MCP-инструмента в код не попадает: связь «контракт ↔ реализация» —
      по имени Go-обработчика (``contract.go_handler``, SDD §7, тест S-9);
    * **HTTP-вызов к Grafana** — ``grafana_request`` / ``ds_query``: единственная
      точка сети домена поверх ``HttpTransport``; заголовок ``X-Grafana-Org-Id``
      ставит транспорт из ``org_id`` вызова (``core.orgid``), лимит тела ответа —
      ``cfg.max_body_bytes``;
    * **единый формат ответа** — ``ToolResult`` → ``to_mcp``: ``content[0].text``
      с JSON-телом ``{tool, datasourceUid, ...}``; список инструментов отдаётся
      структурой ``{"<ключ>": [...]}``, остальные — своим JSON-объектом;
    * **единый разбор ошибок** — ``backend_error`` превращает HTTP-ответ бэкенда
      в текст Go-версии (``query returned status %d: %s``) и в
      ``BackendError`` с полем ``status``; ``ToolError`` — доменная ошибка
      (валидация, неподдерживаемый datasource) с прежним текстом Go;
    * **пагинация/лимиты** — ``paginate`` (обход страниц с потолком) и
      ``truncate_list`` (серверный лимит ``page*limit`` + локальный срез).

Границы: модуль не знает имён инструментов и не содержит сетевых вызовов вне
``grafana_request``/``ds_query``; домены — только поверх этих функций.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Iterator, Sequence
from urllib.parse import quote

from ..clients.transport import HttpResponse
from ..core.config import Config
from ..core.context import ToolContext
from ..core.errors import BackendError, McpgError, NetworkError, ToolNotFoundError
from ..core.orgid import resolve_org_id
from .registry import ToolRegistry

#: ключи контекста вызова, которые кладёт ``ToolRegistry.call`` (см. registry.py)
CTX_TOOL = "__tool__"
CTX_CONTRACT = "__contract__"

#: доменная ошибка реализации (валидация аргументов, неподдерживаемый datasource)
DEFAULT_TIMEOUT_S = 30.0


class ToolError(McpgError):
    """Ошибка реализации инструмента с текстом прежней (Go) версии.

    Отдельный класс, чтобы матрица ошибок (Э-2) могла отличать доменные сбои от
    транспортных; MCP-конверт при этом остаётся прежним (``isError: true``).
    """

    code = "tool_error"


# --- регистрация -------------------------------------------------------------


@dataclass
class ImplBinding:
    """Связь «Go-обработчик → функция реализации» для одного контракта модуля."""

    name: str
    handler_key: str
    func: Callable[..., Any]


def _impl(registry: ToolRegistry, name: str, func: Callable[..., Any],
          module: str) -> None:
    """Зарегистрировать реализацию одного инструмента (``implemented=True``)."""
    registry.register_from_spec(name, func, module, implemented=True)


def _contracts_by_handler(registry: ToolRegistry) -> dict[str, Any]:
    """Индекс контрактов профиля по Go-обработчику (для регистрации вне модуля).

    Строится по контрактам реестра один раз за вызов ``register_impls``; имя
    инструмента из индекса берётся как поле контракта, а не литералом в коде.
    """
    index: dict[str, Any] = {}
    for contract in registry.contracts():
        key = (getattr(contract, "go_handler", "") or "").strip()
        if key and key not in index:
            index[key] = contract
    return index


def _owns(registry: ToolRegistry, contract: Any, mod: str) -> bool:
    """Домен ``mod`` — владелец контракта?

    Домены бывают двух ролей. Домен-«носитель» (``alerting`` охватывает ещё и
    ``unassigned``) видит чужие контракты: их обработчик живёт в домене, который
    контракт объявил. Владелец определяется ролью модуля (``DOMAIN_ROLE``):
    ``unassigned`` — носитель, любой другой модуль — владелец своих контрактов.
    Двойник реестра без модулей доменов считается владельцем всего отданного.
    """
    try:
        from .registry import _iter_domain_modules

        domains = {m.rsplit(".", 1)[-1] for m in _iter_domain_modules()}
    except ImportError:
        return True
    if not domains:
        return True
    contract_module = getattr(contract, "module", None)
    if contract_module is None:
        return True  # двойник контракта без модуля (тесты): домен владеет отданным
    contract_module = _tail(contract_module)
    if contract_module and contract_module == "unassigned":
        # контракт не объявлен ни в одном Go-домене: владельцем становится
        # тот, чья таблица HANDLERS принесла его Go-обработчик
        return True
    return _tail(mod) == contract_module


def _tail(module: Any) -> str:
    """Имя модуля без пакета (``mcpg.tools.alerting`` -> ``alerting``)."""
    return str(module or "").rsplit(".", 1)[-1]


def _bound_handler_keys(registry: ToolRegistry) -> set[str]:
    """Go-обработчики, уже привязанные к контракту (без заглушек).

    ``registry.handler_keys()`` отдаёт ключ для любого зарегистрированного
    инструмента — включая заглушки, у которых обработчик ещё не приделан. Для
    второго прохода нужны только РЕАЛЬНЫЕ привязки: заглушка модуля-владельца не
    должна мешать модулю, где Go эту функцию зарегистрировал.
    """
    return {(t.contract.go_handler or "").strip() for t in registry.all() if not t.is_stub}


def _all_contracts(registry: ToolRegistry) -> ToolRegistry:
    """Обёртка «реестр без профиля» для поиска контракта, которого нет в снимке."""
    import mcpg_spec

    from .registry import ToolRegistry as _Registry

    return _Registry(list(mcpg_spec.load_contracts()), profile=None)


def register_impls(
    registry: ToolRegistry,
    module: str,
    handlers: dict[str, Callable[..., Any]],
    module_name: str = "",
) -> list[ImplBinding]:
    """Зарегистрировать все инструменты модуля: по Go-обработчику из контракта.

    ``handlers`` — таблица домена ``{го-обработчик: функция}``. Для каждого
    контракта модуля берётся ``contract.go_handler``; если ключа нет — домен
    обязан быть *неполным* осознанно: такой контракт регистрируется заглушкой
    (``register_stub``), чтобы реестр оставался полным (119/119), а S-4c и
    манифест ``expected_implemented.json`` показывали домен недоделанным.

    Второй проход — для Go-регистраций чужого дома: функция объявлена в контракте
    другого модуля (SDD: ``(нет)`` → ``unassigned``), а Go регистрирует её в
    этом домене (``dashboard_versions.go`` → ``AddDashboardTools``). Контракт
    ищется по Go-обработчику: снимок профиля → полный набор SDD (только имена,
    которые профиль объявляет). Дом инструмента по SDD не меняется: если его уже
    отдал модуль-владелец заглушкой, привязка перезаписывает эту заглушку.
    Возвращает список фактических связей (для отчёта/диагностики).
    """
    mod = module_name or module
    out: list[ImplBinding] = []
    # Обработчики, привязанные к контрактам ЛЮБОГО модуля этого домена (см. ниже)
    bound: set[str] = set()
    for contract in registry.contracts_of_module(module):
        key = (contract.go_handler or "").strip()
        func = handlers.get(key)
        if func is None:
            # Контракт вне Go-домена без обработчика в этом модуле — не наш:
            # заглушку для ``unassigned`` ставит сам модуль-носитель последним.
            # Иначе 5 новых контрактов v2.10.0 оседали бы заглушками в alerting
            # и ломали S-4c «домен реализован».
            if _tail(getattr(contract, "module", "")) == "unassigned":
                continue
            # Заглушку ставит обёртка — один хозяин (``dmo``/``plain``): реестр
            # обязан остаться полным (119/119), а недоделанность домена видна в
            # S-4c. В профиле ``ro`` объявлено 99 контрактов, write-инструментов нет
            # вовсе — заглушек не ставим (F-7). Чужой контракт (``unassigned``) домен
            # не присваивает: его отдаёт сам домен Go-регистрации.
            if registry.profile != "ro" and _owns(registry, contract, mod):
                registry.register_stub(contract.name, mod)
            continue
        _impl(registry, contract.name, func, mod)
        bound.add(key)
        out.append(ImplBinding(name=contract.name, handler_key=key, func=func))
    # Обработчик, чей контракт объявлен ВНЕ этого модуля (Go кладёт регистрацию
    # одного файла в чужой домен: функция из ``dashboard_versions.go``
    # регистрируется в ``AddDashboardTools``). Для канона (dmo/plain) такой
    # контракт ОБЯЗАН существовать — иначе код молча пропал бы из продукта;
    # реализация привязывается по Go-обработчику, имя инструмента в коде
    # по-прежнему не упоминается (S-9).
    rest = sorted(set(handlers) - set(bound))
    if rest and hasattr(registry, "contracts"):
        by_handler = _contracts_by_handler(registry)
        full_index = None
        for key in list(rest):
            contract = by_handler.get(key)
            if contract is not None and (contract.go_handler or "").strip() != key:
                contract = None
            if contract is not None and not _owns(registry, contract, mod):
                # обработчик Go регистрирует в этом домене, но контракт объявлен
                # в ДРУГОМ домене — не наш случай (там регистрирует владелец)
                contract = None
            if contract is None:
                # профиль-снимок мог не содержать контракт: ищем по ПОЛНОМУ набору
                # SDD и берём инструмент, только если профиль его объявляет
                if full_index is None:
                    full_index = _contracts_by_handler(_all_contracts(registry))
                contract = full_index.get(key)
                if contract is None or contract.name not in registry.spec_names():
                    continue
            if key in _bound_handler_keys(registry):
                reg_tool = registry.find(contract.name) if hasattr(registry, "find") else None
                current = _tail(getattr(reg_tool, "module", "")) if reg_tool is not None else ""
                if reg_tool is not None and reg_tool.is_stub and current and current != _tail(mod):
                    # контракт держит лишь заглушка, причём не этого домена:
                    # реализацию приносит тот домен, где Go её регистрирует
                    registry.rebind(contract.name, handlers[key], mod)
                    bound.add(key)
                    rest.remove(key)
                    out.append(ImplBinding(name=contract.name, handler_key=key,
                                           func=handlers[key]))
                    continue
                continue  # обработчик уже привязан к контракту (другим доменом)
            if contract.name in registry.names():
                # контракт уже занят (заглушкой другого модуля): реализацию
                # приносит тот домен, где Go кладёт регистрацию обработчика
                registry.rebind(contract.name, handlers[key], mod)
                bound.add(key)
                rest.remove(key)
                out.append(ImplBinding(name=contract.name, handler_key=key,
                                       func=handlers[key]))
                continue
            # Контракт объявлен ВНЕ этого модуля (``unassigned``): домен лишь носит
            # его Go-обработчик — реализацию приносит тот, где Go её регистрирует.
            if not _owns(registry, contract, mod):
                registry.note_skip(mod, key, handlers[key])
                bound.add(key)
                rest.remove(key)
                continue
            _impl(registry, contract.name, handlers[key], mod)
            bound.add(key)
            rest.remove(key)
            out.append(ImplBinding(name=contract.name, handler_key=key, func=handlers[key]))
        extra = sorted(set(handlers) - bound)
        if extra:
            # Профиль-подмножество (З-3е, F-1): обработчик, у которого нет контракта
            # в текущем профиле, — вне режима запуска продукта. Это НЕ дефект
            # модуля: пропускаем с явной записью (реестр ведёт журнал пропусков).
            # Для канона (dmo) контракты обязаны быть все — расхождение падение.
            if registry.is_subset_profile():
                for key in extra:
                    registry.note_skip(mod, key, handlers[key])
                return out
            raise ToolError(
                f"реализации без контракта в модуле {module}: {extra} "
                f"(ключ — имя Go-обработчика из контракта)")
    return out


def tool_name(args: dict[str, Any]) -> str:
    """Имя инструмента из контекста вызова (кладёт ``ToolRegistry.call``)."""
    return str(args.get(CTX_TOOL) or "")


def contract_of(args: dict[str, Any]) -> Any:
    """Контракт SDD текущего вызова (кладёт ``ToolRegistry.call``)."""
    return args.get(CTX_CONTRACT)


def org_of(ctx: ToolContext, args: dict[str, Any]) -> int:
    """Целевой org вызова: ``ctx.org_id`` (посчитан сервером) или ``orgId``."""
    org = getattr(ctx, "org_id", 0)
    if org:
        return org
    return resolve_org_id(ctx.cfg, args)


# --- результат и конверт -----------------------------------------------------


@dataclass
class ToolResult:
    """Результат инструмента: JSON-тело и, опционально, порядок ключей."""

    payload: Any
    tool: str = ""
    notes: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(self.payload, ensure_ascii=False, sort_keys=False)

    def to_mcp(self, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        """MCP-конверт: ``content[0].text`` с JSON тела (как Go-версия).

        ``meta`` (или ``notes`` результата) — единственная точка ``_meta`` в
        конверте (З-3е, F-3): домены не дописывают ``_meta`` руками.
        """
        out: dict[str, Any] = {
            "content": [{"type": "text", "text": self.to_json()}],
            "isError": False,
        }
        m = dict(self.notes or {})
        m.update(meta or {})
        if m:
            out["_meta"] = m
        return out


def with_meta(meta: dict[str, Any], payload: Any = None,
              args: dict[str, Any] | None = None) -> ToolResult:
    """Результат с ``_meta`` в общем конверте (единственная точка, F-3).

    ``payload`` — содержимое ``content[0].text``; ``meta`` уходит в ``_meta``
    MCP-конверта через ``ToolResult.to_mcp``.
    """
    res = ToolResult(payload=payload, tool=tool_name(args or {}))
    res.notes = dict(meta)
    return res


def ok(payload: Any, args: dict[str, Any] | None = None) -> ToolResult:
    """Стандартный успешный результат: ``ToolResult`` → MCP-конверт."""
    return ToolResult(payload=payload, tool=tool_name(args or {}))


def list_result(key: str, items: Sequence[Any], args: dict[str, Any] | None = None,
                **extra: Any) -> ToolResult:
    """Результат-список: ``{"<key>": [...]}`` (+ дополнительные поля)."""
    payload: dict[str, Any] = {key: list(items)}
    payload.update(extra)
    return ToolResult(payload=payload, tool=tool_name(args or {}))


# --- ошибки ------------------------------------------------------------------


def backend_error(resp: HttpResponse, *, what: str = "query") -> BackendError:
    """HTTP-ответ бэкенда с кодом ≥ 400 → ``BackendError`` с текстом Go-версии.

    Формат сообщения повторяет Go: ``query returned status 500: <тело 1024 Б>``.
    """
    body = resp.text()[:1024].strip()
    return BackendError(
        f"{what} returned status {resp.status}: {body}",
        status=resp.status,
        detail={"url": resp.url, "method": ""},
    )


def json_body(resp: HttpResponse, exc_cls: type[McpgError] = ToolError) -> Any:
    """Разобрать тело ответа как JSON; ошибка разбора — доменная ошибка."""
    try:
        return json.loads(resp.body.decode("utf-8") or "null")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise exc_cls(
            f"ответ не является JSON ({resp.status}): {resp.text()[:200]}"
        ) from exc


def path_escape(segment: Any) -> str:
    """Сегмент пути URL с экранированием (порт ``url.PathEscape`` Go).

    Один ``/`` внутри UID/ID превратил бы сегмент в два, поэтому экранирование
    обязательно; ``safe=""`` — чтобы ``/`` стал ``%2F`` (как в Go).
    """
    return quote(str(segment), safe="")


def empty_body(resp: HttpResponse) -> bool:
    """Ответ без содержимого: пустое тело или ``null`` (204/«нет данных»).

    Точка нужна там, где Go различает «204 No Content» и «ответ без
    разбираемого тела»: пустое тело не считается ошибкой формы.
    """
    if not resp.body:
        return True
    text = resp.body.decode("utf-8", errors="replace").strip()
    return text in ("", "null")


# --- HTTP к Grafana ----------------------------------------------------------


def grafana_request(
    ctx: ToolContext,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | Sequence[tuple[str, Any]] | None = None,  # dict или список пар (дубли ключей: ``filter``, ``state``)
    json_payload: Any = None,
    args: dict[str, Any] | None = None,
    what: str = "request",
    accept_status: Iterable[int] = (),
    extra_headers: dict[str, str] | None = None,
) -> HttpResponse:
    """Запрос к Grafana через транспорт ядра (единственная точка сети домена).

    ``org_id`` берётся из аргумента ``orgId`` (динамический режим) или из
    статической конфигурации — как в ``core.orgid``; заголовок
    ``X-Grafana-Org-Id`` ставит ``HttpTransport.build_headers``. Коды из
    ``accept_status`` возвращаются как есть (для инструментов, отдающих статус).
    """
    cfg: Config = ctx.cfg
    org = org_of(ctx, args or {})
    headers = dict(extra_headers or {})
    if headers:
        resp = ctx.grafana().api_request(method, path, params=params, body=json_payload,
                                         org=org, extra_headers=headers)
    else:
        resp = ctx.grafana().api_request(method, path, params=params, body=json_payload,
                                         org=org)
    if resp.status >= 400 and resp.status not in set(accept_status):
        raise backend_error(resp, what=what)
    if len(resp.body) > cfg.max_body_bytes:
        raise ToolError(
            f"ответ превышает лимит {cfg.max_body_bytes} Б — сузьте запрос")
    return resp


def absolute_request(
    ctx: ToolContext,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | Sequence[tuple[str, Any]] | None = None,
    json_payload: Any = None,
    args: dict[str, Any] | None = None,
    what: str = "request",
    accept_status: Iterable[int] = (),
    extra_headers: dict[str, str] | None = None,
) -> HttpResponse:
    """Запрос по **абсолютному** URL через транспорт ядра (вторая модель адреса).

    Нужен там, где API живёт не на Grafana-хосте (OnCall API из настроек плагина,
    Agent Observability — прокси ресурсов). Правила те же, что у
    ``grafana_request``: лимит тела, единый текст ошибки бэкенда, org-заголовок
    транспорта; повторные query-параметры (``label``) передаются списком пар.
    """
    cfg: Config = ctx.cfg
    org = org_of(ctx, args or {})
    resp = ctx.grafana().api_request(method, url, params=params, body=json_payload,
                                     org=org, extra_headers=dict(extra_headers or {}))
    if resp.status >= 400 and resp.status not in set(accept_status):
        raise backend_error(resp, what=what)
    if len(resp.body) > cfg.max_body_bytes:
        raise ToolError(
            f"ответ превышает лимит {cfg.max_body_bytes} Б — сузьте запрос")
    return resp


def datasource(uid: str, ctx: ToolContext, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Метаданные datasource по uid: ``GET /api/datasources/uid/<uid>``.

    Порт ``getDatasourceByUID`` упрощён: при 404 — внятная ошибка «not found»
    (текст Go-версии); fallback через ``/api/frontend/settings`` — в следующей
    итерации (см. отчёт З-2 §«не проверено»).
    """
    resp = ctx.grafana().api_request("GET", f"/api/datasources/uid/{uid}",
                                     org=org_of(ctx, args or {}))
    if resp.status == 404:
        raise ToolError(
            f"datasource with UID '{uid}' not found. "
            f"Please check if the datasource exists and is accessible", )
    if resp.status >= 400:
        raise backend_error(resp, what="get datasource by uid")
    data = json_body(resp)
    if not isinstance(data, dict):
        raise ToolError(f"неожиданный формат описания datasource {uid!r}")
    return data


def json_data_string(ds: dict[str, Any], key: str) -> str:
    """``jsonData[key]`` как строка (пустая, если нет/не строка)."""
    raw = ds.get("jsonData") or {}
    if not isinstance(raw, dict):
        return ""
    val = raw.get(key)
    return val if isinstance(val, str) else ""


def fill_datasource_defaults(
    ds: dict[str, Any],
    catalog: list[str],
    database: list[str],
    region: list[str],
) -> None:
    """Заполнить пустые catalog/database/region значениями из datasource.

    Порт ``fillDatasourceDefaults`` (Go: указатели на строки → здесь списки из
    одного элемента, мутируется по месту).
    """
    if catalog[0] == "":
        catalog[0] = json_data_string(ds, "catalog")
    if database[0] == "":
        database[0] = str(ds.get("database") or "")
        if database[0] == "":
            database[0] = json_data_string(ds, "database")
        if database[0] == "":
            database[0] = json_data_string(ds, "defaultDatabase")
    if region[0] == "":
        region[0] = json_data_string(ds, "defaultRegion")


# --- пагинация и лимиты ------------------------------------------------------


def paginate(
    fetch_page: Callable[[int, int], list[Any]],
    *,
    limit: int,
    max_pages: int = 20,
    min_limit: int = 1,
    max_limit: int = 1000,
) -> list[Any]:
    """Собрать страницы ``fetch_page(page, size)`` до короткой/пустой страницы.

    ``limit`` — размер страницы, нормализуется к ``[min_limit, max_limit]``.
    Обход прекращается на короткой/пустой странице или по потолку ``max_pages``
    (страховка от сервера, который игнорирует ``limit``); итог обрезается до
    ``min_limit/max_limit``-нормализованного значения, чтобы «страница-обманка»
    не нарушала ``limit``. Возвращает плоский список.
    """
    size = max(min_limit, min(int(limit or min_limit), max_limit))
    out: list[Any] = []
    for page in range(1, max_pages + 1):
        chunk = list(fetch_page(page, size))
        out.extend(chunk)
        if len(chunk) < size:
            return out[:size]
    return out[:size]


def truncate_list(items: Sequence[Any], limit: int) -> list[Any]:
    """Локальный срез после серверного лимита (порт «page*limit → срез»)."""
    if limit and limit > 0:
        return list(items)[:limit]
    return list(items)


# --- время -------------------------------------------------------------------

_RFC3339_FORMATS = ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ")


def parse_rfc3339(text: str) -> datetime | None:
    """RFC3339/RFC3339Nano → aware datetime (UTC); ``None``, если не разобрано."""
    raw = (text or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def unix_millis(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def relative_shift(text: str, now: datetime | None = None) -> datetime | None:
    """``now`` / ``now-1h`` / ``now+30m`` → datetime (UTC); иначе ``None``.

    Поддержаны единицы ``s/m/h/d/w`` (Go-пакет ``gtime`` поддерживает больше;
    остальные форматы — прямое чтение ISO/RFC3339 вызывающей стороной).
    """
    raw = (text or "").strip()
    if raw == "now":
        return now or datetime.now(timezone.utc)
    if not raw.startswith("now"):
        return None
    rest = raw[3:]
    if not rest:
        return now or datetime.now(timezone.utc)
    sign = rest[0]
    if sign not in "+-":
        return None
    unit = rest[-1]
    num = rest[1:-1]
    scale = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}.get(unit)
    if scale is None or not num.isdigit():
        return None
    seconds = int(num) * scale * (1 if sign == "+" else -1)
    base = now or datetime.now(timezone.utc)
    return datetime.fromtimestamp(base.timestamp() + seconds, tz=timezone.utc)


def cache_key(*parts: Any) -> str:
    """Короткий ключ кэша без секретов (md5 от строкового представления)."""
    raw = "\x00".join(str(p) for p in parts).encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:16]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def monotonic() -> float:
    return time.monotonic()


# --- время запроса (З-3в: единый разбор времени для всех доменов) --------------
#
# Эталон — Go ``gtime.TimeRange.ParseFrom/ParseTo`` (пакет
# ``grafana-plugin-sdk-go/backend/gtime``), которым пользуются ВСЕ домены,
# принимающие ``startTime``/``endTime``/``startRfc3339``/``endRfc3339``.
# Поэтому разбор живёт здесь, а не в домене: второй формат времени — признак
# дефекта ``_util``, а не реализация.

#: подсказка Go (``timeParamHint``) — дословно: один и тот же текст у всех доменов
TIME_PARAM_HINT = (
    "Timestamps without a timezone offset are interpreted as UTC; include an "
    "offset like '-05:00' or use relative syntax like 'now-1h'"
)

#: длительность в относительной записи (gtime): ``1.5h``, ``2h45m``, ``500ms``
_REL_PART = re.compile(r"(\d+(?:\.\d+)?)(ns|us|µs|ms|s|m|h|d|w|y)")
_REL_UNIT_S = {
    "ns": 0.0, "us": 0.0, "µs": 0.0, "ms": 0.001,
    "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0, "w": 604800.0,
    "y": 31536000.0,
}

#: суффиксы unix-времени: ``1738519200000`` (мс), с точкой — секунды/мс
_UNIX_MS_MIN = 1e11


class TimeParseError(ToolError):
    """Строка времени не разобрана (текст Go-версии + подсказка ``timeParamHint``)."""


def _format_go_time(dt: datetime) -> str:
    """Время в тексте так, как его печатает Go: ``2006-01-02T15:04:05.999999999Z07:00``."""
    dt = dt.astimezone(timezone.utc)
    frac = f".{dt.microsecond:06d}".rstrip("0") if dt.microsecond else ""
    return f"{dt:%Y-%m-%dT%H:%M:%S}{frac}Z"


def _duration_seconds(text: str) -> float | None:
    """Относительная длительность (``1.5h``, ``2h45m``) → секунды; иначе ``None``."""
    raw = (text or "").strip()
    if not raw:
        return 0.0
    total, pos = 0.0, 0
    for match in _REL_PART.finditer(raw):
        if match.start() != pos:
            return None
        total += float(match.group(1)) * _REL_UNIT_S[match.group(2)]
        pos = match.end()
    return total if pos == len(raw) else None


def parse_time_param(
    text: str,
    *,
    now: datetime | None = None,
    is_end: bool = False,
) -> datetime | None:
    """Разобрать строку времени так же, как Go ``gtime`` (``ParseFrom``/``ParseTo``).

    Поддержано (единый разбор для всех доменов): пустая строка → ``None``
    (Go возвращает нулевое время); RFC3339/RFC3339Nano; unix ms/с — отдельной
    веткой (по величине); ``now`` / ``now-1.5h`` /
    ``now-2h45m`` / ``now/d`` / ``now-1h/h``; ``yesterday``/``today``;
    ISO-дата ``YYYY-MM-DD`` (для ``is_end`` — конец дня, как ``ParseTo``).
    Неразобранное → ``TimeParseError`` с текстом Go-версии и подсказкой
    ``TIME_PARAM_HINT``.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    base = now or datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)

    # RFC3339 / RFC3339Nano — первым (как в Go: time.Parse(time.RFC3339Nano))
    parsed = parse_rfc3339(raw)
    if parsed is not None and ("T" in raw or " " in raw):
        return parsed

    lowered = raw.lower()
    if lowered in ("now", "today", "yesterday"):
        day = base.replace(hour=0, minute=0, second=0, microsecond=0)
        if lowered == "yesterday":
            return day - timedelta(days=1)
        return day + timedelta(days=1) if is_end and lowered == "today" else base

    # относительная запись: now[-+]?<dur>[/<unit>]
    if lowered.startswith("now"):
        rest = raw[3:]
        sign, rounding = 1, ""
        if rest[:1] in ("+", "-"):
            sign = 1 if rest[0] == "+" else -1
            rest = rest[1:]
        if "/" in rest:
            rest, rounding = rest.split("/", 1)
        seconds = _duration_seconds(rest)
        if seconds is None:
            raise TimeParseError(f"не разобрано время {raw!r}. {TIME_PARAM_HINT}")
        moment = datetime.fromtimestamp(base.timestamp() + sign * seconds, tz=timezone.utc)
        if rounding:  # now/d, now/h — gtime округляет к НАЧАЛУ единицы
            unit = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "y": 31536000}.get(rounding)
            if unit is None:
                raise TimeParseError(f"не разобрано округление {raw!r}. {TIME_PARAM_HINT}")
            stamp = int(moment.timestamp()) // unit * unit
            moment = datetime.fromtimestamp(stamp, tz=timezone.utc)
        return moment + timedelta(days=1) if is_end and rounding else moment

    # ISO-дата без времени: для конца периода — конец дня (Go ParseTo)
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        try:
            day = datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)
        except ValueError:
            day = None
        if day is not None:
            return day + timedelta(days=1) if is_end else day

    # unix: по величине (мс ≈ 1.7e12, с ≈ 1.7e9); дробное — секунды с долей
    if re.fullmatch(r"\d{9,19}(\.\d+)?", raw):
        value = float(raw)
        if "." not in raw and value >= _UNIX_MS_MIN:
            value /= 1000.0
        return datetime.fromtimestamp(value, tz=timezone.utc)

    raise TimeParseError(f"не разобрано время {raw!r}. {TIME_PARAM_HINT}")


def parse_window(
    start: str,
    end: str,
    *,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Пара ``start``/``end`` в одном разборе (Go ``parseStartTime``/``parseEndTime``).

    ``start`` — начало (``ParseFrom``), ``end`` — конец (``ParseTo``, дата — конец
    дня). Пустые значения → нулевое время (``datetime.min``, как Go ``time.Time{}``).
    """
    base = now or datetime.now(timezone.utc)
    left = parse_time_param(start, now=base, is_end=False) or datetime.min.replace(tzinfo=timezone.utc)
    right = parse_time_param(end, now=base, is_end=True) or datetime.min.replace(tzinfo=timezone.utc)
    return left, right


def prom_time(dt: datetime | None) -> str:
    """Время для параметра ``time`` Prometheus/Grafana — RFC3339 без дробной части.

    Формат ответа самой Prometheus-совместимой datasource (``time`` мгновенного
    запроса, ``start``/``end``/``step`` диапазона) — секунды с дробью; единая
    точка — здесь, чтобы домены не собирали второй формат.
    """
    if dt is None or dt == datetime.min.replace(tzinfo=timezone.utc):
        return ""
    return _format_go_time(dt)


# --- время Tempo: эпоха в СЕКУНДАХ и в НАНОСЕКУНДАХ (Go ``tempoParse*``) -------


def unix_nanos(dt: datetime | None) -> int:
    """Unix-время в наносекундах (Go ``t.UnixNano()``); ``None`` → 0.

    Границы ``datetime`` — микросекунды, в нано — ×1000: точность эталона
    ограничена тем же (Go хранит нано, но вход у нас — строки времени).
    """
    if dt is None:
        return 0
    return int(dt.timestamp()) * 1_000_000_000 + dt.microsecond * 1000


def epoch_seconds(dt: datetime | None) -> str:
    """Unix-секунды строкой (Go ``fmt.Sprintf("%d", t.Unix())``); пусто → ``""``."""
    if dt is None:
        return ""
    return str(int(dt.timestamp()))


def epoch_nanos(dt: datetime | None) -> str:
    """Unix-наносекунды строкой (Go ``fmt.Sprintf("%d", t.UnixNano())``)."""
    if dt is None:
        return ""
    return str(unix_nanos(dt))


def tempo_time_bounds(
    start: str,
    end: str,
    *,
    unit: str = "s",
    now: datetime | None = None,
) -> dict[str, str]:
    """Границы окна Tempo с умолчаниями: ``start`` пусто → ``now-1h``, ``end`` → ``now``.

    Порт ``tempoDefaultTimeBoundsSeconds`` (``unit="s"``) и
    ``tempoDefaultTimeBoundsNanos`` (``unit="n"``): один разбор времени
    (``parse_time_param``) и одна точка вывода эпохи — второй формат времени
    домен не собирает. ``unit="n"`` — nanosecond-precision epoch, как требуют
    endpoints ``/api/metrics/*``.
    """
    if unit not in ("s", "n"):
        raise ToolError(f"tempo: неизвестная единица эпохи {unit!r} (s|n)")
    base = now or datetime.now(timezone.utc)
    if start == "":
        left = base - timedelta(hours=1)
    else:
        try:
            left = parse_time_param(start, now=base, is_end=False)
        except TimeParseError as exc:
            raise ToolError(f"invalid start time: {exc}") from exc
    if end == "":
        right = base
    else:
        try:
            right = parse_time_param(end, now=base, is_end=True)
        except TimeParseError as exc:
            raise ToolError(f"invalid end time: {exc}") from exc
    conv = epoch_seconds if unit == "s" else epoch_nanos
    return {"start": conv(left), "end": conv(right)}


# --- формы рядов Prometheus (matrix / vector / scalar / string) ----------------


def prom_result_type(value: Any) -> str:
    """``resultType`` конверта Prometheus: ``matrix``/``vector``/``scalar``/``string``.

    Понимает обе формы: конверт API (``{"resultType":…, "result":…}``) и уже
    распакованный список рядов (``matrix`` — список с ``values``, ``vector`` —
    с ``value``).
    """
    if isinstance(value, dict):
        declared = value.get("resultType") or value.get("result_type")
        if isinstance(declared, str) and declared in PROM_RESULT_TYPES:
            return declared
        return prom_result_type(value.get("result") or [])
    if isinstance(value, (list, tuple)):
        if not value:
            return "vector"
        first = value[0] if isinstance(value[0], dict) else {}
        return "matrix" if "values" in first else "vector"
    # скаляр без конверта (число/строка одиночным значением)
    return "scalar"


#: допустимые ``resultType`` Prometheus API
PROM_RESULT_TYPES = ("matrix", "vector", "scalar", "string")


def prom_series_items(value: Any, hint: str | None = None) -> list[dict[str, Any]]:
    """Ряды Prometheus как список словарей (``metric`` + ``values``/``value``).

    ``scalar``/``string`` (в API — ``[<ts>, "<value>"]``) приводятся к одному
    ряду ``{"metric": {}, "value": [...]}`` — вызывающий видит одну форму.
    ``hint`` — явный ``resultType`` конверта (нужен там, где сам ``result``
    не отличим от пары «время-значение»).
    """
    if isinstance(value, dict):
        return prom_series_items(value.get("result"),
                                 value.get("resultType") or value.get("result_type"))
    if not isinstance(value, (list, tuple)):
        return []
    kind = hint if hint in PROM_RESULT_TYPES else prom_result_type(value)
    if kind in ("scalar", "string"):
        return [{"metric": {}, "value": list(value)}] if len(value) == 2 else []
    return [item for item in value if isinstance(item, dict)]


def prom_series_points(item: dict[str, Any]) -> list[list[Any]]:
    """Точки ряда ``[[ts, "value"], …]``: ``values`` (matrix) или ``value`` (vector)."""
    values = item.get("values")
    if isinstance(values, list):
        return values
    single = item.get("value")
    return [single] if isinstance(single, list) else []


def prom_metric(item: dict[str, Any]) -> dict[str, str]:
    """Метки ряда (``metric``) как dict строк (пустой, если меток нет)."""
    metric = item.get("metric") or {}
    if not isinstance(metric, dict):
        return {}
    return {str(k): str(v) for k, v in metric.items()}


def prom_legend(metric: dict[str, Any], keys: Sequence[str] | None = None) -> str:
    """Легенда ряда: ``{k="v", …}`` в порядке ключей (по умолчанию — все, сортировка).

    Порядок ``keys`` — приоритет домена (напр. ``("job", "instance")``); ключи вне
    списка добавляются в алфавитном порядке. Пустые метки → ``""``.
    """
    if not metric:
        return ""
    ordered = [k for k in (keys or []) if k in metric]
    ordered += sorted(k for k in metric if k not in ordered)
    body = ", ".join(f'{k}="{metric[k]}"' for k in ordered)
    return "{" + body + "}"


# --- селекторы Prometheus (``matches`` в label names/values) --------------------

_MATCH_TYPES = {"": "=", "=": "=", "!=": "!=", "=~": "=~", "!~": "!~"}


def prom_selector(selector: Any) -> str:
    """Селектор ``{name="v", name!="v"}`` из структуры ``matches`` Go-версии.

    Go ``Selector.String()``: значения **в одинарных кавычках**, тип по умолчанию
    ``=``, разделитель ``, ``. Неизвестный тип → ``ToolError`` с текстом Go
    (``invalid matcher type: <t>``).
    """
    filters = selector.get("filters") if isinstance(selector, dict) else selector
    if not filters:
        return "{}"
    parts: list[str] = []
    for item in filters:
        if not isinstance(item, dict):
            raise ToolError(f"неожиданный формат селектора: {item!r}")
        name = str(item.get("name") or "")
        value = str(item.get("value") or "")
        raw_type = str(item.get("type") or "")
        if raw_type not in _MATCH_TYPES:
            raise ToolError(f"invalid matcher type: {raw_type}")
        parts.append(f"{name}{_MATCH_TYPES[raw_type]}'{value}'")
    return "{" + ", ".join(parts) + "}"


__all__ = [
    "CTX_TOOL",
    "CTX_CONTRACT",
    "DEFAULT_TIMEOUT_S",
    "ToolError",
    "ToolResult",
    "ImplBinding",
    "register_impls",
    "tool_name",
    "contract_of",
    "org_of",
    "ok",
    "list_result",
    "backend_error",
    "json_body",
    "path_escape",
    "empty_body",
    "grafana_request",
    "absolute_request",
    "datasource",
    "json_data_string",
    "fill_datasource_defaults",
    "paginate",
    "truncate_list",
    "parse_rfc3339",
    "unix_millis",
    "relative_shift",
    "cache_key",
    "now_utc",
    "monotonic",
    "NetworkError",
    # З-3в: время запроса, формы рядов и селекторы Prometheus
    "TIME_PARAM_HINT",
    "TimeParseError",
    "parse_time_param",
    "parse_window",
    "prom_time",
    "PROM_RESULT_TYPES",
    "prom_result_type",
    "prom_series_items",
    "prom_series_points",
    "prom_metric",
    "prom_legend",
    "prom_selector",
]
