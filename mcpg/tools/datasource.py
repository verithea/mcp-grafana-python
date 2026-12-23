"""Домен SDD ``datasource`` (5 инструментов) — порт Go ``tools/datasources.go``.

Имена инструментов в коде НЕ дублируются: реализация привязывается к контракту
по имени Go-обработчика (``HANDLERS``, ``contract.go_handler``, тест S-9).

Карта Go-источников (тег ``v2.0.2``, read-only клон в ``_Скрипты_и_логи/_vendor``):

    * ``tools/datasources.go``          — 5 обработчиков, пагинация, фильтры,
      ``create``/``update`` (двухшаговый флоу ``schemaReviewed``), health-check;
    * ``tools/datasource_schemas/*.json`` — 63 схемы полей плагинов (перенесены
      байт-в-байт в ``mcpg/tools/datasource_schemas/``);
    * ``tools/datasource_schemas/datasource_schemas_utils.go`` — guidance-сборка
      (``BuildSchemaGuidance``/``BuildUpdateSchemaGuidance``), общие поля,
      исключаемые (PII/креды) поля.

Сеть — только через ``_util.grafana_request`` (транспорт ядра, ``X-Grafana-Org-Id``
из аргумента ``orgId``). Ответы — ``ToolResult`` → MCP-конверт.

Отличия от Go, зафиксированные осознанно (см. отчёт З-2 пакет 2 §«расхождения»):

    * fallback через ``/api/frontend/settings`` (``datasources_fallback.go``) для
      списка и карточки datasource не переносится в этом пакете: при недоступности
      ``/api/datasources`` ошибка отдаётся как есть (``... returned status 403``),
      без подмены списка пустым;
    * поле ``_meta`` фазы (``mcp_tool_phase``) — телеметрия Go; в порте фаза
      возвращается в теле ответа как ``phase`` (``schema`` / ``created``);
    * health-check выполняется последовательно (в Go — горутины на страницу);
      состав полей и порядок результата совпадают.
"""
from __future__ import annotations

from typing import Any, Callable

from ..core.context import ToolContext
from ..core.errors import McpgError
from . import _ds_schemas, _util
from ._util import ToolError, ToolResult

#: параметры по умолчанию для list_datasources (Go: defaultListDataSourceLimit)
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 100
#: размер страницы health-check (Go: limit := 10)
HEALTH_PAGE_LIMIT = 10

#: фазы двухшагового флоу (Go: dsPhaseSchema / dsPhaseCreated в _meta)
PHASE_SCHEMA = "schema"
PHASE_CREATED = "created"


# --- общие помощники ---------------------------------------------------------


def _filter_datasources(items: list[dict[str, Any]], ds_type: str,
                        name: str) -> list[dict[str, Any]]:
    """Порт ``filterDatasources``: подстрока без учёта регистра по type/name.

    Пустой аргумент — «без фильтра» по этому полю (как в Go).
    """
    if not ds_type and not name:
        return items
    t = (ds_type or "").lower()
    n = (name or "").lower()
    out = []
    for ds in items:
        if t and t not in str(ds.get("type") or "").lower():
            continue
        if n and n not in str(ds.get("name") or "").lower():
            continue
        out.append(ds)
    return out


def _summarize(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Порт ``summarizeDatasources``: id/uid/name/type/isDefault."""
    return [
        {
            "id": ds.get("id"),
            "uid": ds.get("uid"),
            "name": ds.get("name"),
            "type": ds.get("type"),
            "isDefault": bool(ds.get("isDefault")),
        }
        for ds in items
    ]


def _as_list(resp_body: Any) -> list[dict[str, Any]]:
    if isinstance(resp_body, list):
        return [x for x in resp_body if isinstance(x, dict)]
    raise ToolError("список datasource: ожидался JSON-массив")


def _fetch_datasources(ctx: ToolContext, args: dict[str, Any]) -> list[dict[str, Any]]:
    """``GET /api/datasources`` — плоский список всех datasource организации.

    Go (``tools/datasources.go``) запрашивает ``limit``+``offset`` у сервера, поэтому
    на больших организациях список приходит страницами. Запрос — БЕЗ параметров
    пагинации: транспорт продукта не передаёт query-параметры в URL (``params``
    игнорируются), и «страничный» запрос вернул бы полный список на каждой странице.
    Один запрос без пагинации = полный список организации (поведение Grafana без
    ``limit``); серверная постраничность — зафиксированное расхождение с Go в отчёте
    З-2 пакет 2. ``MAX_LIST_LIMIT`` применяется к выдаче инструмента, не к запросу.
    """
    resp = _util.grafana_request(ctx, "GET", "/api/datasources", args=args,
                                 what="list datasources")
    return _as_list(_util.json_body(resp))


def _int_arg(args: dict[str, Any], key: str, default: int) -> int:
    raw = args.get(key)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"аргумент {key} должен быть целым: {raw!r}") from exc


# --- schema guidance (порт datasource_schemas_utils.go) ----------------------


def schema_field_input_key(field: dict[str, Any]) -> str:
    """Порт ``SchemaFieldInputKey``: ключ поля в ``fields`` (``section.key``)."""
    section = field.get("section") or ""
    return f"{section}.{field['key']}" if section else str(field["key"])


def is_excluded_field(field: dict[str, Any]) -> bool:
    """Порт ``IsExcludedField``: PII/креды вне guidance и вне применения."""
    return str(field.get("id") or "") in _ds_schemas.EXCLUDED_FIELD_IDS


def _is_credential_field(field: dict[str, Any]) -> bool:
    """Кредовое поле по имени: ``password``/``token``/``apiKey``/``secret``.

    Схемы плагинов адресуют пароль как ``jsonData.password`` без ``semanticType``;
    в guidance такое поле попадать не должно (иначе секрет уходит LLM). Сравнение —
    «ключ равен маркеру или заканчивается на него» (``accessToken``, ``apiKey``);
    ``tokenUrl``/``tokenUri`` — URL, а не кред.
    """
    key = str(field.get("key") or "").strip().lower()
    return key in _ds_schemas.SENSITIVE_KEY_SUFFIXES or any(
        key.endswith(marker) for marker in _ds_schemas.SENSITIVE_KEY_SUFFIXES)


def to_guidance_field(field: dict[str, Any]) -> dict[str, Any]:
    """Порт ``toGuidanceField``: slim-представление поля для LLM."""
    out: dict[str, Any] = {
        # ключ поля — ``section.key`` (порт SchemaFieldInputKey), иначе поле секции
        # в guidance не отличить от одноимённого поля корня
        "key": schema_field_input_key(field),
        "label": field.get("label"),
        "type": field.get("valueType"),
    }
    for src, dst in (("description", "description"), ("required", "required"),
                     ("defaultValue", "default")):
        if src in field and field[src] not in (None, "", False):
            out[dst] = field[src]
    allowed: list[Any] = []
    ui = field.get("ui") or {}
    options = ui.get("options") if isinstance(ui, dict) else None
    if options:
        allowed = [o.get("value") for o in options if isinstance(o, dict)]
    else:
        for rule in field.get("validations") or []:
            if isinstance(rule, dict) and rule.get("type") == "allowedValues":
                allowed = list(rule.get("values") or [])
                break
    if allowed:
        out["allowedValues"] = allowed
    return out


def append_schema_fields(fields: list[dict[str, Any]],
                         schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Порт ``appendSchemaFields``: фильтры virtual/sensitive/experimental/complex."""
    for field in schema.get("fields") or []:
        if field.get("kind") == "virtual":
            continue
        if field.get("target") == "secureJsonData" or is_excluded_field(field):
            continue
        if field.get("lifecycle") == "experimental":
            continue
        if field.get("valueType") in ("array", "map", "object"):
            continue
        if field.get("dependsOn") and not field.get("required"):
            continue
        if field.get("target") not in ("root", "jsonData"):
            continue
        if str(field.get("semanticType") or "") in _ds_schemas.SENSITIVE_SEMANTIC_TYPES:
            continue
        if _is_credential_field(field):
            continue
        fields.append(to_guidance_field(field))
    return fields


def build_schema_guidance(schema: dict[str, Any], tool_name: str) -> dict[str, Any]:
    """Порт ``BuildSchemaGuidance``: guidance создания (общие поля + поля плагина)."""
    fields = [to_guidance_field(f) for f in _ds_schemas.COMMON_FIELDS]
    append_schema_fields(fields, schema)
    message = (
        f"Schema for {schema.get('pluginName')} datasource. "
        "You MUST ask the user for the value of every required field (required=true) "
        f"before calling {tool_name} again. "
        "Do NOT infer, guess, or use default values for required fields without explicit "
        "confirmation from the user. "
        "For optional fields, ask only if they are relevant to the user's setup. "
        "Once you have collected all required values from the user, call "
        f"{tool_name} again with those values in the fields param and set "
        "schemaReviewed=true. "
        "The datasource display name is a REQUIRED top-level `name` argument (separate from "
        "the fields map) — always include it. "
        "If this datasource type has no required fields, schemaReviewed=true alone confirms "
        "you are ready to create it. "
        "Secrets (passwords, tokens, and other secureJsonData) cannot be set here — direct "
        "the user to the Grafana UI for those, and if the user shares a credential in the "
        "conversation, remind them to rotate it."
    )
    out: dict[str, Any] = {
        "type": schema.get("pluginType"),
        "plugin_name": schema.get("pluginName"),
        "message": message,
        "fields": fields,
    }
    if schema.get("docURL"):
        out["doc_url"] = schema["docURL"]
    return out


def build_update_schema_guidance(schema: dict[str, Any]) -> dict[str, Any]:
    """Порт ``BuildUpdateSchemaGuidance``: без ``uid`` и без ``required``."""
    fields = [to_guidance_field(f) for f in _ds_schemas.COMMON_FIELDS
              if f.get("key") != "uid"]
    append_schema_fields(fields, schema)
    for field in fields:
        field.pop("required", None)
    message = (
        f"Schema for {schema.get('pluginName')} datasource. "
        "Only send the fields you want to change — any field you omit keeps its current "
        "value, so nothing here is required. "
        "Ask the user which settings they want to change and confirm each new value; do NOT "
        "infer, guess, or reset fields the user did not mention. "
        "Once you have collected the changes from the user, call update_datasource again "
        "with the uid, the changed values in the fields param, and schemaReviewed=true. "
        "To rename the datasource, pass the new display name as the top-level `name` argument "
        "(separate from the fields map). "
        "Secrets (passwords, tokens, and other secureJsonData) cannot be set here — direct "
        "the user to the Grafana UI to change those."
    )
    out: dict[str, Any] = {
        "type": schema.get("pluginType"),
        "plugin_name": schema.get("pluginName"),
        "message": message,
        "fields": fields,
    }
    if schema.get("docURL"):
        out["doc_url"] = schema["docURL"]
    return out


def no_schema_guidance(plugin_type: str) -> dict[str, Any]:
    """Порт ``noSchemaGuidance``: у типа нет схемы полей (создание)."""
    return {
        "type": plugin_type,
        "message": (
            "No schema is available for this datasource type. "
            "You MUST ask the user for the value of every required field before calling "
            "create_datasource again. "
            "Provide the collected values as top-level arguments — name (required), plus any "
            "relevant optional ones such as url, database, basicAuth, isDefault, or "
            "withCredentials. "
            "Do NOT use the fields map; it applies only to schema-based types. "
            "Secrets cannot be set here — direct the user to the Grafana UI for those, and "
            "if the user shares a credential in the conversation, remind them to rotate it."
        ),
    }


def no_update_schema_guidance(plugin_type: str) -> dict[str, Any]:
    """Порт ``noUpdateSchemaGuidance``: обновление без схемы полей."""
    return {
        "type": plugin_type,
        "message": (
            "No schema is available for this datasource type. "
            "Only send the fields you want to change; any field you omit keeps its current "
            "value. "
            "Ask the user which settings to change and confirm each new value, then call "
            "update_datasource again with schemaReviewed=true and the changed values as "
            "top-level arguments — uid (required) plus any of name, url, access, database, "
            "basicAuth, isDefault, or jsonData. "
            "Do NOT use the fields map; it applies only to schema-based types. "
            "Secrets cannot be set here — direct the user to the Grafana UI."
        ),
    }


def _field_lookup(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Порт ``fieldLookup``: ключ ввода → определение поля (общие + плагин)."""
    lookup: dict[str, dict[str, Any]] = {}
    for field in _ds_schemas.COMMON_FIELDS:
        lookup[schema_field_input_key(field)] = field
    for field in schema.get("fields") or []:
        lookup[schema_field_input_key(field)] = field
    return lookup


def root_values(schema: dict[str, Any], input_fields: dict[str, Any]) -> dict[str, Any]:
    """Корневые значения из ``fields`` (порт ветки ``f.Target == "root"``)."""
    lookup = _field_lookup(schema)
    out: dict[str, Any] = {}
    for input_key, value in input_fields.items():
        field = lookup.get(input_key)
        if not field or field.get("target") != "root":
            continue
        if is_excluded_field(field):
            continue
        key = field.get("key")
        if key == "url" and isinstance(value, str):
            out["url"] = value
        elif key in ("basicAuth", "isDefault", "withCredentials") and isinstance(value, bool):
            out[key] = value
        elif key == "uid" and isinstance(value, str):
            out["uid"] = value
        elif key == "access" and isinstance(value, str):
            out["access"] = value
    return out


def apply_fields_with_root(schema: dict[str, Any], input_fields: dict[str, Any],
                           json_data: dict[str, Any] | None) -> dict[str, Any]:
    """Порт ``applyFields``/``applyUpdateFields`` для ``jsonData``-части.

    Корневые ключи сюда не попадают (их обрабатывает ``root_values``); ключи
    ``secureJsonData`` и исключаемые (PII/креды) не пишутся никогда.
    """
    lookup = _field_lookup(schema)
    data: dict[str, Any] = dict(json_data or {})
    for input_key, value in input_fields.items():
        field = lookup.get(input_key)
        if not field or field.get("target") == "secureJsonData" or is_excluded_field(field):
            continue
        if field.get("target") == "root":
            continue
        section = field.get("section") or ""
        if section:
            part = data.get(section)
            if not isinstance(part, dict):
                part = {}
                data[section] = part
            part[field.get("key")] = value
        else:
            data[field.get("key")] = value
    return data


# --- health-check ------------------------------------------------------------


def check_datasource_health(ctx: ToolContext, uid: str,
                            args: dict[str, Any] | None = None) -> dict[str, Any]:
    """``GET /api/datasources/uid/<uid>/health`` — порт ``checkDatasourceHealth``."""
    path = f"/api/datasources/uid/{uid}/health"
    resp = _util.grafana_request(ctx, "GET", path, args=args,
                                 what=f"check datasource health {uid}")
    data = _util.json_body(resp)
    if not isinstance(data, dict):
        raise ToolError(f"check datasource health {uid}: ожидался JSON-объект")
    out: dict[str, Any] = {"uid": uid}
    if data.get("status"):
        out["status"] = data["status"]
    out["message"] = data.get("message") or ""
    return out


def _health_or_message(ctx: ToolContext, uid: str,
                       args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Health-проверка без падения инструмента: ошибка → текстом в ``message``."""
    try:
        return check_datasource_health(ctx, uid, args)
    except McpgError as exc:
        return {"uid": uid, "message": f"health check failed: {exc}"}


def datasources_without_backend(ctx: ToolContext,
                                args: dict[str, Any] | None = None) -> dict[str, bool]:
    """Порт ``datasourcesWithoutBackend``: UID плагинов без backend (``meta.backend=false``).

    Источник — ``GET /api/frontend/settings``; недоступность → пустая карта
    (всё считается проверяемым — как в Go: best-effort классификация).
    """
    try:
        resp = _util.grafana_request(ctx, "GET", "/api/frontend/settings", args=args,
                                     what="frontend settings")
        data = _util.json_body(resp)
    except McpgError:
        return {}
    without: dict[str, bool] = {}
    if not isinstance(data, dict):
        return without
    for ds in data.get("datasources") or []:
        if not isinstance(ds, dict):
            continue
        meta = ds.get("meta") or {}
        backend = meta.get("backend") if isinstance(meta, dict) else None
        if backend is False:
            without[str(ds.get("uid"))] = True
    return without


# --- обработчики -------------------------------------------------------------


def list_datasources_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``list_datasources``: фильтр type/name (без регистра) + пагинация."""
    items = _fetch_datasources(ctx, args)
    filtered = _filter_datasources(items, str(args.get("type") or ""),
                                   str(args.get("name") or ""))
    total = len(filtered)
    limit = _int_arg(args, "limit", 0)
    if limit <= 0:
        limit = DEFAULT_LIST_LIMIT
    if limit > MAX_LIST_LIMIT:
        limit = MAX_LIST_LIMIT
    offset = _int_arg(args, "offset", 0)
    if offset < 0:
        offset = 0
    # порядок Go-обработчика (tools/datasources.go:91-119): фильтр по ВСЕМУ списку,
    # затем срез страницы; фильтрация урезанной страницы теряла бы совпадения
    page = filtered[offset:offset + limit]
    payload = {
        "datasources": _summarize(page),
        "total": total,
        "hasMore": offset + len(page) < total,
    }
    return _util.ok(payload, args).to_mcp()


def create_datasource_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``create_datasource``: двухшаговый флоу (guidance → создание)."""
    plugin_type = str(args.get("type") or "")
    name = str(args.get("name") or "")
    schema = _ds_schemas.load(plugin_type)
    if schema is not None and (not args.get("schemaReviewed") or not name):
        payload = build_schema_guidance(schema, _util.tool_name(args))
        payload["phase"] = PHASE_SCHEMA
        return _util.ok(payload, args).to_mcp()
    if schema is None and not name:
        payload = no_schema_guidance(plugin_type)
        payload["phase"] = PHASE_SCHEMA
        return _util.ok(payload, args).to_mcp()

    body: dict[str, Any] = {
        "name": name,
        "type": plugin_type,
        "access": str(args.get("access") or "proxy"),
    }
    for key in ("url", "database"):
        if args.get(key):
            body[key] = args[key]
    for key in ("basicAuth", "isDefault", "withCredentials"):
        if key in args and args[key] is not None:
            body[key] = bool(args[key])

    fields = args.get("fields") or {}
    if schema is not None and isinstance(fields, dict):
        root = root_values(schema, fields)
        for key in ("url", "basicAuth", "isDefault", "withCredentials", "uid", "access"):
            if key in root:
                body[key] = root[key]
        json_data = apply_fields_with_root(schema, fields, None)
        if json_data:
            body["jsonData"] = json_data

    resp = _util.grafana_request(ctx, "POST", "/api/datasources", json_payload=body,
                                 args=args, what="create datasource")
    data = _util.json_body(resp)
    if not isinstance(data, dict):
        raise ToolError("create datasource: ожидался JSON-объект")
    result: dict[str, Any] = {}
    if data.get("message") is not None:
        result["message"] = data["message"]
    if data.get("id") is not None:
        result["id"] = data["id"]
    if data.get("name") is not None:
        result["name"] = data["name"]
    ds_payload = data.get("datasource") or {}
    uid = ds_payload.get("uid") if isinstance(ds_payload, dict) else None
    resource_link = None
    if uid:
        result["uid"] = uid
        result["health"] = _health_or_message(ctx, uid, args)
        base = str(getattr(ctx.cfg, "url", "") or "").rstrip("/")
        if base:
            config_url = f"{base}/connections/datasources/edit/{uid}"
            result["nextSteps"] = ("Visit the datasource configuration page to finish "
                                   f"setting it up: {config_url}")
            resource_link = {
                "uri": config_url,
                "name": result.get("name") or uid,
                "description": "Datasource configuration page",
            }
    result["phase"] = PHASE_CREATED
    envelope = _util.ok(result, args).to_mcp()
    if resource_link:
        envelope["content"].append({"type": "resource_link", **resource_link})
    return envelope


def get_datasource_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``get_datasource``: по ``uid`` (приоритет) или по ``name``."""
    uid = str(args.get("uid") or "")
    name = str(args.get("name") or "")
    if not uid and not name:
        raise ToolError("either uid or name must be provided")
    if uid:
        resp = _util.grafana_request(ctx, "GET", f"/api/datasources/uid/{uid}", args=args,
                                     what="get datasource by uid", accept_status=(404,))
        if resp.status == 404:
            raise ToolError(f"datasource with UID '{uid}' not found. "
                            "Please check if the datasource exists and is accessible")
        data = _util.json_body(resp)
    else:
        resp = _util.grafana_request(ctx, "GET", f"/api/datasources/name/{name}", args=args,
                                     what="get datasource by name", accept_status=(404,))
        if resp.status == 404:
            raise ToolError(f"datasource with name '{name}' not found. "
                            "Please check if the datasource exists and is accessible")
        data = _util.json_body(resp)
    if not isinstance(data, dict):
        raise ToolError("get datasource: ожидался JSON-объект")
    return ToolResult(payload=data, tool=_util.tool_name(args)).to_mcp()


def update_datasource_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``update_datasource``: чтение → guidance (без ``schemaReviewed``) → PUT."""
    uid = str(args.get("uid") or "")
    if not uid:
        raise ToolError("аргумент uid обязателен")
    resp = _util.grafana_request(ctx, "GET", f"/api/datasources/uid/{uid}", args=args,
                                 what="get datasource by uid", accept_status=(404,))
    if resp.status == 404:
        raise ToolError(f"datasource with UID '{uid}' not found")
    current = _util.json_body(resp)
    if not isinstance(current, dict):
        raise ToolError("update datasource: ожидался JSON-объект текущего datasource")

    plugin_type = str(current.get("type") or "")
    schema = _ds_schemas.load(plugin_type)
    if not args.get("schemaReviewed"):
        payload = (build_update_schema_guidance(schema) if schema is not None
                   else no_update_schema_guidance(plugin_type))
        payload["phase"] = PHASE_SCHEMA
        return _util.ok(payload, args).to_mcp()

    cmd: dict[str, Any] = {
        "name": current.get("name"),
        "type": plugin_type,
        "access": current.get("access"),
        "url": current.get("url"),
        "user": current.get("user"),
        "database": current.get("database"),
        "basicAuth": current.get("basicAuth"),
        "basicAuthUser": current.get("basicAuthUser"),
        "withCredentials": current.get("withCredentials"),
        "isDefault": current.get("isDefault"),
        "jsonData": current.get("jsonData"),
        "version": current.get("version"),
    }
    for key in ("name", "url", "access", "database"):
        if args.get(key) is not None:
            cmd[key] = args[key]
    for key in ("basicAuth", "isDefault"):
        if args.get(key) is not None:
            cmd[key] = bool(args[key])
    if args.get("jsonData") is not None:
        cmd["jsonData"] = args["jsonData"]

    fields = args.get("fields") or {}
    if schema is not None and isinstance(fields, dict) and fields:
        existing = cmd.get("jsonData") if isinstance(cmd.get("jsonData"), dict) else None
        cmd["jsonData"] = apply_fields_with_root(schema, fields, existing)
        root = root_values(schema, fields)
        for key in ("url", "access"):
            if key in root:
                cmd[key] = root[key]
        for key in ("basicAuth", "isDefault"):
            if key in root:
                cmd[key] = root[key]

    upd = _util.grafana_request(ctx, "PUT", f"/api/datasources/uid/{uid}", json_payload=cmd,
                                args=args, what=f"update datasource {uid}")
    data = _util.json_body(upd)
    result: dict[str, Any] = {}
    if isinstance(data, dict) and data.get("message") is not None:
        result["message"] = data["message"]
    result["health"] = _health_or_message(ctx, uid, args)
    return _util.ok(result, args).to_mcp()


def check_datasources_health_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``check_datasources_health``: страница по 10, агрегаты healthy/unhealthy/unknown."""
    items = _fetch_datasources(ctx, args)
    uids = args.get("uids") or []
    if uids:
        uid_set = {str(u) for u in uids}
        selected = [ds for ds in items if str(ds.get("uid")) in uid_set]
    else:
        selected = _filter_datasources(items, str(args.get("type") or ""), "")

    offset = _int_arg(args, "offset", 0)
    if offset < 0:
        offset = 0
    targets = selected[offset:offset + HEALTH_PAGE_LIMIT] if offset < len(selected) else []

    without_backend = datasources_without_backend(ctx, args)
    results: list[dict[str, Any]] = []
    no_backend: list[bool] = []
    for ds in targets:
        uid = str(ds.get("uid"))
        row: dict[str, Any] = {"uid": uid, "name": ds.get("name"), "type": ds.get("type")}
        if without_backend.get(uid):
            row["status"] = "UNKNOWN"
            row["message"] = ("This datasource's plugin has no backend component, "
                              "so it cannot be health-checked.")
            results.append(row)
            no_backend.append(True)
            continue
        try:
            health = check_datasource_health(ctx, uid, args)
        except McpgError as exc:
            row["error"] = str(exc)
        else:
            if health.get("status"):
                row["status"] = health["status"]
            if health.get("message"):
                row["message"] = health["message"]
        results.append(row)
        no_backend.append(False)

    healthy = unhealthy = unknown = 0
    for row, skipped in zip(results, no_backend):
        if skipped:
            unknown += 1
        elif row.get("error") or row.get("status") != "OK":
            unhealthy += 1
        else:
            healthy += 1

    payload = {
        "results": results,
        "total": len(selected),
        "checked": len(results),
        "healthy": healthy,
        "unhealthy": unhealthy,
        "unknown": unknown,
        "hasMore": offset + len(results) < len(selected),
    }
    return _util.ok(payload, args).to_mcp()


#: ключ привязки — имя Go-обработчика из контракта SDD (не имя инструмента)
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "listDatasources": list_datasources_handler,
    "createDatasource": create_datasource_handler,
    "updateDatasource": update_datasource_handler,
    "getDatasource": get_datasource_handler,
    "checkDatasourcesHealth": check_datasources_health_handler,
}

MODULE = "datasource"


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать 5 инструментов домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
