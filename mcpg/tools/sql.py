"""Модуль домена sql (домен Go ``AddSQLTools``, 4 инструмента) — реализация волны 1.

Порт Go-файлов (источник — клон `_Скрипты_и_логи/_vendor/mcp-grafana`, тег v2.0.2):

    tools/sql_tools.go      — обработчики query/list/describe, ds-query runner
    tools/sql/dialect.go    — интерфейс диалектов, общие помощники (макросы, LIMIT)
    tools/sql/athena.go     — Athena: /api/ds/query для query; /resources для list
    tools/sql/clickhouse.go — ClickHouse: system.databases/system.tables/system.columns
    tools/sql/mysql.go      — MySQL: INFORMATION_SCHEMA
    tools/sql/postgres.go   — PostgreSQL (оба типа: grafana-postgresql-datasource, postgres)
    tools/sql/mssql.go      — MSSQL: INFORMATION_SCHEMA, SELECT TOP
    tools/sql/snowflake.go  — Snowflake: INFORMATION_SCHEMA, TO_TIMESTAMP_NTZ

Принципы, заданные постановкой З-2:

* **имена инструментов в коде не пишутся** — связь «контракт ↔ реализация» идёт
  через ``HANDLERS = {<Go-обработчик>: <функция>}`` и ``contract.go_handler``
  (тест S-9); при регистрации обёртка ``_util.register_impls`` сама проходит по
  контрактам модуля;
* **сеть — только через ``_util.grafana_request``** (транспорт ядра с org-заголовком
  ``X-Grafana-Org-Id`` из аргумента ``orgId`` и лимитом тела ответа);
* **ошибки — единым форматом**: ``_util.backend_error`` (HTTP ≥ 400) и
  ``_util.ToolError`` (доменная валидация) с текстом прежней Go-версии;
* **лимиты**: ``EnforceSQLLimit`` (умолчание 100, потолок 1000), серверные
  ``LIMIT 500``/``TOP 500`` в списках и локальный срез в ``list_*``.

Формат ответа (порт структур Go):

    query_sql          → {"columns", "rows", "rowCount", ["processedQuery"],
                          ["hints"]}                       (sql.SQLQueryResult)
    list_sql_databases → {"databases": [...], "truncated": bool}
    list_sql_tables    → {"tables": [...], "truncated": bool}
    describe_sql_table → {"columns": [...]}

``truncated`` — аддитивное поле Python-порта: признак, что сервер отдал более
500 строк и список усечён до серверного лимита.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .registry import ToolRegistry
from ._util import (
    ToolError,
    ToolResult,
    contract_of,
    datasource,
    fill_datasource_defaults,
    grafana_request,
    json_body,
    now_utc,
    parse_rfc3339,
    relative_shift,
)

DOMAIN_GO = "AddSQLTools"
MODULE = "sql"

# --- константы диалектов (tools/sql/dialect.go) ------------------------------

DEFAULT_SQL_LIMIT = 100
MAX_SQL_LIMIT = 1000
LIST_SERVER_LIMIT = 500          # LIMIT 500 / TOP 500 в list_* диалектов

CLICKHOUSE_DS = "grafana-clickhouse-datasource"
SNOWFLAKE_DS = "grafana-snowflake-datasource"
ATHENA_DS = "grafana-athena-datasource"
MYSQL_DS = "mysql"
POSTGRES_DS = "grafana-postgresql-datasource"
POSTGRES_LEGACY_DS = "postgres"
MSSQL_DS = "mssql"

_RESPONSE_LIMIT_BYTES = 10 * 1024 * 1024      # defaultResponseLimitBytes (Go)
_DS_QUERY_PATH = "/api/ds/query"

IDENT_RE = re.compile(r"^[a-zA-Z0-9_]+$")
MACRO_RE = re.compile(r"\$__([a-zA-Z0-9_]+)")
TIME_FILTER_RE = re.compile(r"\$__timeFilter\(([^)]+)\)")
DATE_FILTER_RE = re.compile(r"\$__dateFilter\(([^)]+)\)")
UNIX_FILTER_RE = re.compile(r"\$__unixEpochFilter\(([^)]+)\)")
LIMIT_RE = re.compile(r"(?i)\bLIMIT\s+\d+")
LIMIT_NUM_RE = re.compile(r"\d+")
MSSQL_TOP_RE = re.compile(r"(?i)\bSELECT(\s+DISTINCT)?\s+TOP\s+\(?(\d+)\)?")
MSSQL_SELECT_RE = re.compile(r"(?i)^SELECT(\s+DISTINCT)?\s+")


# --- общие помощники (dialect.go) --------------------------------------------


def validate_identifier(name: str, field: str) -> None:
    """``ValidateSQLIdentifier``: пусто — ок; иначе только [A-Za-z0-9_]."""
    if not name:
        return
    if not IDENT_RE.match(name):
        raise ToolError(
            f"invalid {field}: must contain only letters, numbers, and underscores")


def replace_whole_macros(query: str, values: dict[str, str]) -> str:
    """Заменить только целые токены ``$__name`` (не трогать ``$__toTime`` и т.п.)."""

    def _sub(match: re.Match[str]) -> str:
        return values.get(match.group(1), match.group(0))

    return MACRO_RE.sub(_sub, query)


def substitute_variables(query: str, variables: dict[str, Any] | None) -> str:
    """``substituteVariables``: ``${var}`` и ``$var`` (только известные имена)."""
    if not variables:
        return query
    out = query
    for name, value in variables.items():
        text = "" if value is None else str(value)
        out = out.replace("${" + name + "}", text).replace("$" + name, text)
    return out


def enforce_sql_limit(query: str, requested: int,
                      default_limit: int = DEFAULT_SQL_LIMIT,
                      max_limit: int = MAX_SQL_LIMIT) -> str:
    """``EnforceSQLLimit``: добавить LIMIT или урезать существующий до потолка."""
    limit = requested if requested and requested > 0 else default_limit
    if limit > max_limit:
        limit = max_limit
    if LIMIT_RE.search(query):
        def _cap(match: re.Match[str]) -> str:
            num = LIMIT_NUM_RE.search(match.group(0))
            existing = int(num.group(0)) if num else 0
            if existing > max_limit:
                return f"LIMIT {max_limit}"
            return match.group(0)

        return LIMIT_RE.sub(_cap, query)
    text = query.strip()
    if text.endswith(";"):
        text = text[:-1]
    return f"{text} LIMIT {limit}"


def _interval_seconds(start: datetime, end: datetime) -> int:
    seconds = int((end - start).total_seconds()) // 1000
    return seconds if seconds >= 1 else 1


def _iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _date(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")


# --- диалекты ----------------------------------------------------------------


@dataclass
class Dialect:
    """Диалект SQL-бэкенда (порт ``sql.Dialect``; list/describe — методы ниже)."""

    key: str
    datasource_types: tuple[str, ...]
    default_format: Any
    macro_style: str          # postgres | mysql | mssql | clickhouse | athena | snowflake
    skip_limit_prefixes: tuple[str, ...] = ()

    # --- макросы ----------------------------------------------------------
    def substitute_macros(self, query: str, start: datetime, end: datetime) -> str:
        seconds = _interval_seconds(start, end)
        millis_from = int(start.timestamp() * 1000)
        millis_to = int(end.timestamp() * 1000)
        style = self.macro_style
        out = query

        def _tf(match: re.Match[str]) -> str:
            column = match.group(1).strip()
            if style in ("postgres", "mysql", "mssql"):
                return f"{column} BETWEEN '{_ts(start)}' AND '{_ts(end)}'"
            if style == "snowflake":
                return (f"{column} >= TO_TIMESTAMP_NTZ('{_ts(start)}') AND "
                        f"{column} <= TO_TIMESTAMP_NTZ('{_ts(end)}')")
            if style == "clickhouse":
                return (f"{column} >= toDateTime({int(start.timestamp())}) AND "
                        f"{column} <= toDateTime({int(end.timestamp())})")
            return f"{column} BETWEEN TIMESTAMP '{_ts(start)}' AND TIMESTAMP '{_ts(end)}'"

        out = TIME_FILTER_RE.sub(_tf, out)
        if style == "athena":
            out = DATE_FILTER_RE.sub(
                lambda m: (f"{m.group(1).strip()} BETWEEN date '{_date(start)}' "
                           f"AND date '{_date(end)}'"), out)
            out = UNIX_FILTER_RE.sub(
                lambda m: (f"{m.group(1).strip()} BETWEEN {int(start.timestamp())} "
                           f"AND {int(end.timestamp())}"), out)
            out = out.replace("$__timeFrom()", f"TIMESTAMP '{_ts(start)}'")
            out = out.replace("$__timeTo()", f"TIMESTAMP '{_ts(end)}'")
        elif style == "snowflake":
            out = out.replace("$__timeFrom", f"TO_TIMESTAMP_NTZ('{_ts(start)}')")
            out = out.replace("$__timeTo", f"TO_TIMESTAMP_NTZ('{_ts(end)}')")
        elif style == "clickhouse":
            pass  # $__timeFrom/$__timeTo — на стороне плагина ClickHouse
        elif style == "postgres":
            out = out.replace("$__timeFrom()", f"'{_ts(start)}'::timestamp")
            out = out.replace("$__timeTo()", f"'{_ts(end)}'::timestamp")
        else:  # mysql, mssql, athena — без ::timestamp
            if style != "athena":
                out = out.replace("$__timeFrom()", f"'{_ts(start)}'")
                out = out.replace("$__timeTo()", f"'{_ts(end)}'")

        interval = f"{seconds}s" if style == "clickhouse" else str(seconds)
        out = replace_whole_macros(out, {
            "from": str(millis_from),
            "to": str(millis_to),
            "interval_ms": str(seconds * 1000),
            "interval": interval,
        })
        return out

    # --- лимит ------------------------------------------------------------
    def enforce_limit(self, query: str, limit: int) -> str:
        upper = query.strip().upper()
        if self.skip_limit_prefixes and upper.startswith(self.skip_limit_prefixes):
            return query
        if self.key == "mssql":
            return self._mssql_limit(query, limit)
        return enforce_sql_limit(query, limit)

    @staticmethod
    def _mssql_limit(query: str, limit: int) -> str:
        effective = limit if limit and limit > 0 else DEFAULT_SQL_LIMIT
        if effective > MAX_SQL_LIMIT:
            effective = MAX_SQL_LIMIT

        def _top(match: re.Match[str]) -> str:
            existing = int(match.group(2))
            if existing > MAX_SQL_LIMIT:
                distinct = match.group(1) or ""
                return f"SELECT{distinct} TOP {MAX_SQL_LIMIT}"
            return match.group(0)

        if MSSQL_TOP_RE.search(query):
            return MSSQL_TOP_RE.sub(_top, query)
        text = query.strip()
        if text.endswith(";"):
            text = text[:-1]
        upper = text.upper()
        if "OFFSET" in upper and "FETCH" in upper:
            return text

        def _select(match: re.Match[str]) -> str:
            return f"{match.group(0).rstrip(' \t')} TOP {effective} "

        return MSSQL_SELECT_RE.sub(_select, text, count=1)

    # --- доп. поля payload -----------------------------------------------
    def extra_payload(self, args: dict[str, Any]) -> dict[str, Any] | None:
        if self.key != "athena":
            return None
        connection: dict[str, Any] = {}
        if args.get("region"):
            connection["region"] = args["region"]
        if args.get("catalog"):
            connection["catalog"] = args["catalog"]
        if args.get("database"):
            connection["database"] = args["database"]
        if args.get("resultReuseEnabled"):
            connection["resultReuseEnabled"] = True
            if int(args.get("resultReuseMaxAgeInMinutes") or 0) > 0:
                connection["resultReuseMaxAgeInMinutes"] = int(args["resultReuseMaxAgeInMinutes"])
        return {"connectionArgs": connection} if connection else None


POSTGRES = Dialect("postgres", (POSTGRES_DS, POSTGRES_LEGACY_DS), "table", "postgres")
MYSQL = Dialect("mysql", (MYSQL_DS,), "table", "mysql",
                skip_limit_prefixes=("SHOW", "DESCRIBE", "SET"))
MSSQL = Dialect("mssql", (MSSQL_DS,), "table", "mssql")
CLICKHOUSE = Dialect("clickhouse", (CLICKHOUSE_DS,), 1, "clickhouse")
SNOWFLAKE = Dialect("snowflake", (SNOWFLAKE_DS,), 1, "snowflake")
ATHENA = Dialect("athena", (ATHENA_DS,), 1, "athena",
                 skip_limit_prefixes=("SHOW", "DESCRIBE"))

DIALECTS: dict[str, Dialect] = {}
for _d in (POSTGRES, MYSQL, MSSQL, CLICKHOUSE, SNOWFLAKE, ATHENA):
    for _t in _d.datasource_types:
        DIALECTS[_t] = _d


def dialect_for(ds_type: str) -> Dialect:
    """``DialectFor``: диалект по типу datasource либо ошибка с перечнем типов."""
    dialect = DIALECTS.get(ds_type)
    if dialect is None:
        supported = ", ".join(sorted({t for d in (POSTGRES, MYSQL, MSSQL, CLICKHOUSE,
                                                 SNOWFLAKE, ATHENA)
                                      for t in d.datasource_types
                                      if t != POSTGRES_LEGACY_DS}))
        raise ToolError(f'unsupported SQL datasource type "{ds_type}"; '
                        f"supported types: {supported}")
    return dialect


def normalize_datasource_type(ds_type: str) -> str:
    """``normalizeDatasourceType`` (run_panel_query.go) — для подсказок пустого ответа."""
    low = (ds_type or "").lower()
    if low in ("prometheus", "stackdriver"):
        return "prometheus"
    if low == "loki":
        return "loki"
    if low == "cloudwatch":
        return "cloudwatch"
    if low == "influxdb":
        return "influxdb"
    for token, name in (("clickhouse", "clickhouse"), ("athena", "athena"),
                        ("snowflake", "snowflake"), ("bigquery", "bigquery")):
        if token in low:
            return name
    if low in ("mysql", "mssql", "postgres", POSTGRES_DS):
        return "postgres" if low in ("postgres", POSTGRES_DS) else low
    return low


# --- транспорт: /api/ds/query и /resources -----------------------------------


def _ds_query(ctx: Any, args: dict[str, Any], start: datetime, end: datetime,
              query: dict[str, Any]) -> dict[str, Any]:
    """``doDSQuery``: POST /api/ds/query → ``QueryDataResponse`` (dict)."""
    payload = {"queries": [query], "from": str(int(start.timestamp() * 1000)),
               "to": str(int(end.timestamp() * 1000))}
    resp = grafana_request(ctx, "POST", _DS_QUERY_PATH, json_payload=payload,
                           args=args, what="query")
    if len(resp.body) > _RESPONSE_LIMIT_BYTES:
        raise ToolError(f"response body exceeds maximum size of {_RESPONSE_LIMIT_BYTES} "
                        f"bytes; try narrowing your query")
    data = json_body(resp)
    if not isinstance(data, dict):
        raise ToolError("unexpected /api/ds/query response shape")
    return data


def _frames_to_rows(query_resp: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """``framesToTabularRows``: кадры SDK → (колонки, строки-словари)."""
    columns: list[str] = []
    rows: list[dict[str, Any]] = []
    responses = query_resp.get("results") or {}
    if not isinstance(responses, dict):
        raise ToolError("unexpected /api/ds/query response: results is not an object")
    for ref_id, result in responses.items():
        if isinstance(result, dict) and result.get("error"):
            raise ToolError(f"query error (refId={ref_id}): {result['error']}")
        frames = (result or {}).get("frames") or [] if isinstance(result, dict) else []
        for frame in frames:
            cols = [str(f.get("name") or "") for f in (frame.get("schema") or {}).get("fields") or []]
            columns = cols
            data = (frame.get("data") or {}).get("values") or []
            length = max((len(v) for v in data if isinstance(v, list)), default=0)
            for i in range(length):
                row: dict[str, Any] = {}
                for idx, col_name in enumerate(cols):
                    values = data[idx] if idx < len(data) and isinstance(data[idx], list) else []
                    row[col_name] = values[i] if i < len(values) else None
                rows.append(row)
    return columns, rows


def _run_sql(ctx: Any, args: dict[str, Any], uid: str, ds_type: str, raw_sql: str,
             fmt: Any, start: datetime, end: datetime,
             extra: dict[str, Any] | None) -> tuple[list[str], list[dict[str, Any]]]:
    """``queryRunner.RunSQL``: сборка query-объекта и разбор кадров."""
    query: dict[str, Any] = {
        "datasource": {"uid": uid, "type": ds_type},
        "rawSql": raw_sql,
        "refId": "A",
        "format": fmt,
    }
    for key, value in (extra or {}).items():
        query[key] = value
    return _frames_to_rows(_ds_query(ctx, args, start, end, query))


def _resource_request(ctx: Any, args: dict[str, Any], uid: str, path: str,
                      body: dict[str, str]) -> bytes:
    """``queryRunner.ResourceRequest``: POST /api/datasources/uid/<uid>/resources<path>."""
    resp = grafana_request(ctx, "POST", f"/api/datasources/uid/{uid}/resources{path}",
                           json_payload=body, args=args, what=f"resource {path}")
    if len(resp.body) > _RESPONSE_LIMIT_BYTES:
        raise ToolError(f"response body exceeds maximum size of {_RESPONSE_LIMIT_BYTES} "
                        f"bytes; try narrowing your query")
    return resp.body


# --- время вызова ------------------------------------------------------------


_TIME_HINT = ("Timestamps without a timezone offset are interpreted as UTC; "
              "include an offset like '-05:00' or use relative syntax like 'now-1h'")


def parse_time_param(raw: str, *, end: bool) -> datetime | None:
    """``parseStartTime``/``parseEndTime``: RFC3339 → now±X → Unix (ms/s)."""
    text = (raw or "").strip()
    if not text:
        return None
    parsed = parse_rfc3339(text)
    if parsed is not None:
        return parsed
    shifted = relative_shift(text)
    if shifted is not None:
        return shifted
    if re.fullmatch(r"\d{13}", text):
        return datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc)
    if re.fullmatch(r"\d{10}", text):
        return datetime.fromtimestamp(int(text), tz=timezone.utc)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        day = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        return day + timedelta(days=1, seconds=-1) if end else day
    raise ToolError(f"parsing {'end' if end else 'start'} time: invalid timestamp {text!r}. "
                    f"{_TIME_HINT}")


def _call_window(args: dict[str, Any]) -> tuple[datetime, datetime]:
    now = now_utc()
    start = parse_time_param(str(args.get("start") or ""), end=False) or (now - timedelta(hours=1))
    end = parse_time_param(str(args.get("end") or ""), end=True) or now
    return start, end


# --- подсказки пустого ответа (tools/hints.go) -------------------------------


def _hints(ds_type: str, args: dict[str, Any], processed: str,
           start: datetime, end: datetime) -> dict[str, Any]:
    kind = normalize_datasource_type(ds_type)
    summary = {
        "clickhouse": "The ClickHouse query returned no rows for the specified parameters.",
        "snowflake": "The Snowflake query returned no rows for the specified parameters.",
        "athena": "The Athena query returned no rows for the specified parameters.",
        "postgres": "The query returned no data for the specified parameters.",
        "mysql": "The query returned no data for the specified parameters.",
    }.get(kind, "The query returned no data for the specified parameters.")
    causes = {
        "clickhouse": [
            "The table may not contain data for the specified time range",
            "The WHERE clause filters may not match any rows",
            "The table or column names may be incorrect",
            "The time column filter may use an incorrect format",
        ],
        "snowflake": [
            "The table may not contain data for the specified time range",
            "The WHERE clause filters may not match any rows",
            "The database/schema/table names may be incorrect (Snowflake identifiers are typically uppercase)",
            "The time column filter may use an incorrect format (use TIMESTAMP_NTZ casts or $__timeFilter)",
        ],
        "athena": [
            "Database or table does not exist in the specified catalog",
            "Column names in query may not match actual table schema",
            "Time range may not overlap with available data or partitions",
            "Query may lack permissions to access the underlying S3 data",
        ],
    }.get(kind, ["No data exists for the specified query parameters",
                 "The time range may not contain any data",
                 "The query filters may be too restrictive"])
    actions = {
        "clickhouse": [
            "Use list_sql_tables to verify the table exists",
            "Use describe_sql_table to check column names and types",
            "Try removing WHERE clause filters to see if the table contains data",
            "Verify time parameters are in Unix milliseconds format",
        ],
        "snowflake": [
            "Use list_sql_tables to verify the table exists",
            "Use describe_sql_table to check column names and types",
            "Try removing WHERE clause filters to see if the table contains data",
            "Verify the datasource's default database/role has access to the table",
        ],
        "athena": [
            "Use list_sql_tables to verify the table exists",
            "Use describe_sql_table to check column names, or run DESCRIBE db.table via query_sql for column types and partition spec",
            "Widen the time range or check partition column values (run DESCRIBE to see partition structure)",
            "Try a simple SELECT * FROM table LIMIT 10 to verify access",
        ],
    }.get(kind, ["Try expanding the time range", "Review and simplify query filters",
                 "Verify that the data source is configured correctly"])
    debug: dict[str, Any] = {}
    if processed and processed != args.get("query"):
        debug["processedQuery"] = processed
    debug["timeRange"] = f"{_iso_z(start)} to {_iso_z(end)}"
    return {"summary": summary, "possibleCauses": causes,
            "suggestedActions": actions, "debug": debug}


# --- list/describe: диалекты -------------------------------------------------


def _str(row: dict[str, Any], key: str) -> str:
    value = row.get(key)
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _int(row: dict[str, Any], key: str) -> int:
    value = row.get(key)
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _list_databases(dialect: Dialect, ctx: Any, args: dict[str, Any], uid: str,
                    ds_type: str) -> list[dict[str, Any]]:
    """Порт ``ListDatabases`` по диалектам (Athena — /resources, остальные — SQL)."""
    win_start = now_utc() - timedelta(hours=1)
    win_end = now_utc()
    if dialect.key == "athena":
        body = {"region": str(args.get("region") or "")}
        catalog = str(args.get("catalog") or "")
        if not catalog:
            names = json.loads(_resource_request(ctx, args, uid, "/catalogs", body) or b"[]")
            return [{"catalog": n} for n in names]
        body["catalog"] = catalog
        names = json.loads(_resource_request(ctx, args, uid, "/databases", body) or b"[]")
        return [{"catalog": catalog, "database": n} for n in names]

    if dialect.key == "postgres":
        sql = ("SELECT schema_name\nFROM information_schema.schemata\n"
               "WHERE schema_name NOT IN ('information_schema', 'pg_catalog')\n"
               "ORDER BY schema_name")
        mapping = (("schema", "schema_name"),)
    elif dialect.key == "mysql":
        sql = ("SELECT SCHEMA_NAME\nFROM INFORMATION_SCHEMA.SCHEMATA\n"
               "WHERE SCHEMA_NAME NOT IN ('information_schema', 'mysql', "
               "'performance_schema', 'sys')\nORDER BY SCHEMA_NAME")
        mapping = (("database", "SCHEMA_NAME"),)
    elif dialect.key == "clickhouse":
        sql = ("SELECT name FROM system.databases WHERE name NOT IN "
               "('system', 'INFORMATION_SCHEMA', 'information_schema') ORDER BY name")
        mapping = (("database", "name"),)
    elif dialect.key == "snowflake":
        validate_identifier(str(args.get("database") or ""), "database")
        database = str(args.get("database") or "")
        source = f"{database}.INFORMATION_SCHEMA.SCHEMATA" if database else "INFORMATION_SCHEMA.SCHEMATA"
        sql = (f"SELECT CATALOG_NAME, SCHEMA_NAME\nFROM {source}\n"
               "WHERE SCHEMA_NAME NOT IN ('INFORMATION_SCHEMA')\n"
               "ORDER BY CATALOG_NAME, SCHEMA_NAME")
        mapping = (("database", "CATALOG_NAME"), ("schema", "SCHEMA_NAME"))
    else:  # mssql
        validate_identifier(str(args.get("database") or ""), "database")
        database = str(args.get("database") or "")
        source = f"{database}.INFORMATION_SCHEMA.SCHEMATA" if database else "INFORMATION_SCHEMA.SCHEMATA"
        sql = (f"SELECT CATALOG_NAME, SCHEMA_NAME\nFROM {source}\n"
               "WHERE SCHEMA_NAME NOT IN ('INFORMATION_SCHEMA', 'sys', 'guest', 'db_owner', "
               "'db_accessadmin', 'db_securityadmin', 'db_ddladmin', 'db_backupoperator', "
               "'db_datareader', 'db_datawriter', 'db_denydatareader', 'db_denydatawriter')\n"
               "ORDER BY SCHEMA_NAME")
        mapping = (("database", "CATALOG_NAME"), ("schema", "SCHEMA_NAME"))

    _, rows = _run_sql(ctx, args, uid, ds_type, sql, dialect.default_format,
                       win_start, win_end, None)
    out: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {}
        for out_key, col in mapping:
            value = _str(row, col)
            if value:
                item[out_key] = value
        out.append(item)
    return out


def _list_tables(dialect: Dialect, ctx: Any, args: dict[str, Any], uid: str,
                 ds_type: str) -> list[dict[str, Any]]:
    win_start = now_utc() - timedelta(hours=1)
    win_end = now_utc()
    database = str(args.get("database") or "")
    schema = str(args.get("schema") or "")
    if dialect.key == "athena":
        body = {k: str(args.get(k) or "") for k in ("region", "catalog", "database") if args.get(k)}
        names = json.loads(_resource_request(ctx, args, uid, "/tables", body) or b"[]")
        return [{"database": database, "schema": str(args.get("catalog") or ""), "name": n}
                for n in names]

    if dialect.key == "postgres":
        validate_identifier(schema, "schema")
        sql = ("SELECT table_schema, table_name, table_type\nFROM information_schema.tables\n"
               "WHERE table_schema NOT IN ('information_schema', 'pg_catalog')")
        if schema:
            sql += f" AND table_schema = '{schema}'"
        sql += f" ORDER BY table_schema, table_name LIMIT {LIST_SERVER_LIMIT}"
        mapping = (("schema", "table_schema"), ("name", "table_name"), ("type", "table_type"))
    elif dialect.key == "mysql":
        validate_identifier(database, "database")
        sql = ("SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE\nFROM INFORMATION_SCHEMA.TABLES\n"
               "WHERE TABLE_SCHEMA NOT IN ('information_schema', 'mysql', "
               "'performance_schema', 'sys')")
        if database:
            sql += f" AND TABLE_SCHEMA = '{database}'"
        sql += f" ORDER BY TABLE_SCHEMA, TABLE_NAME LIMIT {LIST_SERVER_LIMIT}"
        mapping = (("database", "TABLE_SCHEMA"), ("name", "TABLE_NAME"), ("type", "TABLE_TYPE"))
    elif dialect.key == "clickhouse":
        validate_identifier(database, "database")
        sql = ("SELECT database, name, engine, total_rows, total_bytes\nFROM system.tables\n"
               "WHERE database NOT IN ('system', 'INFORMATION_SCHEMA', 'information_schema')")
        if database:
            sql += f" AND database = '{database}'"
        sql += f" ORDER BY database, name LIMIT {LIST_SERVER_LIMIT}"
        mapping = (("database", "database"), ("name", "name"), ("engine", "engine"),
                   ("rowCount", "total_rows"), ("bytes", "total_bytes"))
    elif dialect.key == "snowflake":
        validate_identifier(database, "database")
        validate_identifier(schema, "schema")
        source = f"{database}.INFORMATION_SCHEMA.TABLES" if database else "INFORMATION_SCHEMA.TABLES"
        sql = (f"SELECT TABLE_CATALOG, TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE, ROW_COUNT, BYTES\n"
               f"FROM {source}\nWHERE TABLE_SCHEMA NOT IN ('INFORMATION_SCHEMA')")
        if schema:
            sql += f" AND TABLE_SCHEMA = '{schema}'"
        sql += f" ORDER BY TABLE_CATALOG, TABLE_SCHEMA, TABLE_NAME LIMIT {LIST_SERVER_LIMIT}"
        mapping = (("database", "TABLE_CATALOG"), ("schema", "TABLE_SCHEMA"),
                   ("name", "TABLE_NAME"), ("type", "TABLE_TYPE"),
                   ("rowCount", "ROW_COUNT"), ("bytes", "BYTES"))
    else:  # mssql
        validate_identifier(database, "database")
        validate_identifier(schema, "schema")
        source = f"{database}.INFORMATION_SCHEMA.TABLES" if database else "INFORMATION_SCHEMA.TABLES"
        sql = (f"SELECT TOP {LIST_SERVER_LIMIT} TABLE_CATALOG, TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE\n"
               f"FROM {source}\nWHERE TABLE_SCHEMA NOT IN ('INFORMATION_SCHEMA', 'sys')")
        if schema:
            sql += f" AND TABLE_SCHEMA = '{schema}'"
        sql += " ORDER BY TABLE_SCHEMA, TABLE_NAME"
        mapping = (("database", "TABLE_CATALOG"), ("schema", "TABLE_SCHEMA"),
                   ("name", "TABLE_NAME"), ("type", "TABLE_TYPE"))

    _, rows = _run_sql(ctx, args, uid, ds_type, sql, dialect.default_format,
                       win_start, win_end, None)
    out = []
    for row in rows:
        item = {}
        for out_key, col in mapping:
            if out_key in ("rowCount", "bytes"):
                item[out_key] = _int(row, col)
            else:
                value = _str(row, col)
                if value:
                    item[out_key] = value
        out.append(item)
    return out


def _describe_table(dialect: Dialect, ctx: Any, args: dict[str, Any], uid: str,
                    ds_type: str) -> list[dict[str, Any]]:
    table = str(args.get("table") or "")
    if not table:
        raise ToolError("table is required")
    database = str(args.get("database") or "")
    schema = str(args.get("schema") or "")

    if dialect.key == "athena":
        body = {"table": table}
        body.update({k: str(args.get(k)) for k in ("region", "catalog", "database") if args.get(k)})
        names = json.loads(_resource_request(ctx, args, uid, "/columns", body) or b"[]")
        return [{"name": n} for n in names]

    win_start = now_utc() - timedelta(hours=1)
    win_end = now_utc()

    if dialect.key == "postgres":
        validate_identifier(schema, "schema")
        validate_identifier(table, "table")
        schema = schema or "public"
        sql = (f"SELECT column_name, data_type, is_nullable, column_default\n"
               f"FROM information_schema.columns\n"
               f"WHERE table_schema = '{schema}' AND table_name = '{table}'\n"
               f"ORDER BY ordinal_position")
        mapping = (("name", "column_name"), ("type", "data_type"),
                   ("nullable", "is_nullable"), ("default", "column_default"))
    elif dialect.key == "mysql":
        validate_identifier(database, "database")
        validate_identifier(table, "table")
        sql = (f"SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, COLUMN_COMMENT\n"
               f"FROM INFORMATION_SCHEMA.COLUMNS\nWHERE TABLE_NAME = '{table}'")
        if database:
            sql += f" AND TABLE_SCHEMA = '{database}'"
        sql += " ORDER BY ORDINAL_POSITION"
        mapping = (("name", "COLUMN_NAME"), ("type", "COLUMN_TYPE"),
                   ("nullable", "IS_NULLABLE"), ("default", "COLUMN_DEFAULT"),
                   ("comment", "COLUMN_COMMENT"))
    elif dialect.key == "clickhouse":
        database = database or "default"
        validate_identifier(database, "database")
        validate_identifier(table, "table")
        sql = (f"SELECT name, type, default_kind, default_expression, comment\n"
               f"FROM system.columns\nWHERE database = '{database}' AND table = '{table}'\n"
               f"ORDER BY position")
        mapping = (("name", "name"), ("type", "type"), ("default", "default_expression"),
                   ("comment", "comment"))
    elif dialect.key == "snowflake":
        validate_identifier(database, "database")
        validate_identifier(schema or "PUBLIC", "schema")
        validate_identifier(table, "table")
        schema = schema or "PUBLIC"
        source = f"{database}.INFORMATION_SCHEMA.COLUMNS" if database else "INFORMATION_SCHEMA.COLUMNS"
        sql = (f"SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, COLUMN_DEFAULT, COMMENT\n"
               f"FROM {source}\nWHERE TABLE_SCHEMA = '{schema}' AND TABLE_NAME = '{table}'\n"
               f"ORDER BY ORDINAL_POSITION")
        mapping = (("name", "COLUMN_NAME"), ("type", "DATA_TYPE"),
                   ("nullable", "IS_NULLABLE"), ("default", "COLUMN_DEFAULT"),
                   ("comment", "COMMENT"))
    else:  # mssql
        validate_identifier(database, "database")
        validate_identifier(schema, "schema")
        validate_identifier(table, "table")
        schema = schema or "dbo"
        source = f"{database}.INFORMATION_SCHEMA.COLUMNS" if database else "INFORMATION_SCHEMA.COLUMNS"
        sql = (f"SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, COLUMN_DEFAULT\n"
               f"FROM {source}\nWHERE TABLE_SCHEMA = '{schema}' AND TABLE_NAME = '{table}'\n"
               f"ORDER BY ORDINAL_POSITION")
        mapping = (("name", "COLUMN_NAME"), ("type", "DATA_TYPE"),
                   ("nullable", "IS_NULLABLE"), ("default", "COLUMN_DEFAULT"))

    _, rows = _run_sql(ctx, args, uid, ds_type, sql, dialect.default_format,
                       win_start, win_end, None)
    out = []
    for row in rows:
        item = {}
        for out_key, col in mapping:
            value = _str(row, col)
            if value:
                item[out_key] = value
        out.append(item)
    return out


# --- обработчики (по Go-имени) -----------------------------------------------


def query_sql_handler(args: dict[str, Any], ctx: Any) -> ToolResult:
    """Порт ``querySQLHandler``: datasource → диалект → макросы → лимит → /api/ds/query."""
    uid = str(args.get("datasourceUid") or "")
    ds = datasource(uid, ctx, args)
    ds_type = str(ds.get("type") or "")
    dialect = dialect_for(ds_type)

    catalog, database = [str(args.get("catalog") or "")], [str(args.get("database") or "")]
    region = [str(args.get("region") or "")]
    fill_datasource_defaults(ds, catalog, database, region)

    start, end = _call_window(args)
    processed = dialect.substitute_macros(str(args.get("query") or ""), start, end)
    processed = substitute_variables(processed, args.get("variables"))
    processed = dialect.enforce_limit(processed, int(args.get("limit") or 0))

    columns, rows = _run_sql(ctx, args, uid, ds_type, processed, dialect.default_format,
                             start, end, dialect.extra_payload(args))
    payload: dict[str, Any] = {
        "columns": columns,
        "rows": rows,
        "rowCount": len(rows),
        "processedQuery": processed,
    }
    if not rows:
        payload["hints"] = _hints(ds_type, args, processed, start, end)
    tool = str(getattr(contract_of(args), "name", "") or "")
    return ToolResult(payload=payload, tool=tool)


def list_sql_databases_handler(args: dict[str, Any], ctx: Any) -> ToolResult:
    """Порт ``listSQLDatabasesHandler`` (+ ``truncated``).

    Усечение: Athena отдаёт список имен от плагина (не SQL), поэтому признак
    ``truncated`` для него ``False``; SQL-диалекты ограничены серверным лимитом
    500, и при ровно 500 строках список помечается усечённым.
    """
    uid = str(args.get("datasourceUid") or "")
    ds = datasource(uid, ctx, args)
    ds_type = str(ds.get("type") or "")
    dialect = dialect_for(ds_type)
    items = _list_databases(dialect, ctx, args, uid, ds_type)
    truncated = dialect.key != "athena" and len(items) >= LIST_SERVER_LIMIT
    tool = str(getattr(contract_of(args), "name", "") or "")
    return ToolResult(payload={"databases": items, "truncated": truncated}, tool=tool)


def list_sql_tables_handler(args: dict[str, Any], ctx: Any) -> ToolResult:
    """Порт ``listSQLTablesHandler`` (+ ``truncated``)."""
    uid = str(args.get("datasourceUid") or "")
    ds = datasource(uid, ctx, args)
    ds_type = str(ds.get("type") or "")
    dialect = dialect_for(ds_type)

    catalog, database = [str(args.get("catalog") or "")], [str(args.get("database") or "")]
    region = [str(args.get("region") or "")]
    fill_datasource_defaults(ds, catalog, database, region)
    effective = dict(args)
    effective["catalog"] = catalog[0]
    effective["database"] = database[0]
    effective["region"] = region[0]

    items = _list_tables(dialect, ctx, effective, uid, ds_type)
    truncated = dialect.key != "athena" and len(items) >= LIST_SERVER_LIMIT
    tool = str(getattr(contract_of(args), "name", "") or "")
    return ToolResult(payload={"tables": items, "truncated": truncated}, tool=tool)


def describe_sql_table_handler(args: dict[str, Any], ctx: Any) -> ToolResult:
    """Порт ``describeSQLTableHandler``."""
    uid = str(args.get("datasourceUid") or "")
    ds = datasource(uid, ctx, args)
    ds_type = str(ds.get("type") or "")
    dialect = dialect_for(ds_type)
    items = _describe_table(dialect, ctx, args, uid, ds_type)
    tool = str(getattr(contract_of(args), "name", "") or "")
    return ToolResult(payload={"columns": items}, tool=tool)


#: связь реализаций с контрактами — по имени Go-обработчика (literals of tool names: none)
HANDLERS: dict[str, Callable[[dict[str, Any], Any], ToolResult]] = {
    "querySQLHandler": query_sql_handler,
    "listSQLDatabasesHandler": list_sql_databases_handler,
    "listSQLTablesHandler": list_sql_tables_handler,
    "describeSQLTableHandler": describe_sql_table_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать реализации домена через общую обёртку ``_util``."""
    from . import _util

    # Все 4 контракта модуля реализованы — каркас не генерируется (маркер каркаса
    # отсутствует осознанно, иначе gen_tools отказывается перезаписывать реализацию).
    _util.register_impls(registry, MODULE, HANDLERS, module_name)