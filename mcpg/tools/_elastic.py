"""Общая часть доменов Elasticsearch/OpenSearch и Quickwit (порт ``tools/es_backend.go``).

Вынесено из ``elasticsearch.py``/``quickwit.py``, чтобы NDJSON-запрос ``_msearch``,
сборка query DSL и разбор ответа существовали в одном месте: Go держит их в
``esSearchQuery.build`` / ``executeMSearch`` и переиспользует оба бэкенда.

Тексты ошибок — дословно Go: ``elasticsearch API returned status code %d: %s``,
``no responses returned from _msearch``, ``elasticsearch query error: %v``.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from ..core.context import ToolContext
from . import _util

#: число документов по умолчанию (Go ``DefaultSearchLimit``)
DEFAULT_SEARCH_LIMIT = 10
#: потолок числа документов (Go ``MaxSearchLimit``)
MAX_SEARCH_LIMIT = 100
#: поле времени по умолчанию (Go ``defaultTimeField``)
DEFAULT_TIME_FIELD = "@timestamp"
#: типы datasource, поддерживаемые доменом Elasticsearch (Go-константы)
ELASTICSEARCH_DATASOURCE_TYPE = "elasticsearch"
OPENSEARCH_DATASOURCE_TYPE = "grafana-opensearch-datasource"


def time_field_from_datasource(ds: dict[str, Any]) -> str:
    """Порт ``timeFieldFromDataSource``: ``jsonData.timeField`` либо ``@timestamp``."""
    json_data = ds.get("jsonData") if isinstance(ds.get("jsonData"), dict) else {}
    field = json_data.get("timeField")
    if isinstance(field, str) and field:
        return field
    return DEFAULT_TIME_FIELD


def _rfc3339(dt: datetime | None) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_query(query: str, start_time: datetime | None, end_time: datetime | None,
                size: int, time_field: str, sort_format: str = "") -> dict[str, Any]:
    """Порт ``esSearchQuery.build``: size, sort по полю времени (desc), query DSL."""
    sort_field: dict[str, str] = {"order": "desc"}
    if sort_format:
        sort_field["format"] = sort_format
    return {
        "size": size,
        "sort": [{time_field: sort_field}],
        "query": build_query_clause(query, start_time, end_time, time_field),
    }


def build_query_clause(query: str, start_time: datetime | None,
                       end_time: datetime | None, time_field: str) -> dict[str, Any]:
    """Порт ``buildQueryClause``: match_all, диапазон времени, Lucene/DSL-запрос."""
    if start_time is None and end_time is None and not query:
        return {"match_all": {}}
    must: list[dict[str, Any]] = []
    if start_time is not None or end_time is not None:
        bounds: dict[str, Any] = {}
        if start_time is not None:
            bounds["gte"] = _rfc3339(start_time)
        if end_time is not None:
            bounds["lte"] = _rfc3339(end_time)
        must.append({"range": {time_field: bounds}})
    if query:
        text_clause: dict[str, Any]
        try:
            parsed = json.loads(query)
            text_clause = parsed if isinstance(parsed, dict) else {"query_string": {"query": query}}
        except ValueError:
            text_clause = {"query_string": {"query": query}}
        if not must:
            return text_clause
        must.append(text_clause)
    return {"bool": {"must": must}}


def render_payload(header_index: str, search_query: dict[str, Any]) -> str:
    """NDJSON из двух строк: заголовок индекса и сам запрос (с завершающим \\n)."""
    header = {"index": header_index, "ignore_unavailable": True}
    return json.dumps(header, ensure_ascii=False, separators=(",", ":")) + "\n" \
        + json.dumps(search_query, ensure_ascii=False, separators=(",", ":")) + "\n"


def _timestamp(source: dict[str, Any], time_field: str) -> str:
    """Порт блока timestamp ``executeMSearch``: строка как есть, число — мс → RFC3339."""
    value = source.get(time_field)
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        moment = datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc)
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return ""


def documents_from_response(body: Any, time_field: str) -> list[dict[str, Any]]:
    """Порт ``executeMSearch`` после разбора: hits → документы.

    ``_score`` попадает в ответ только когда он есть (``omitempty``),
    ``fields`` — только непустой; ``timestamp`` — из поля времени.
    """
    responses = body.get("responses") if isinstance(body, dict) else None
    if not isinstance(responses, list) or not responses:
        raise _util.ToolError("no responses returned from _msearch")
    first = responses[0] if isinstance(responses[0], dict) else {}
    if first.get("error"):
        raise _util.ToolError(f"elasticsearch query error: {first['error']}")
    hits_block = first.get("hits") if isinstance(first.get("hits"), dict) else {}
    documents: list[dict[str, Any]] = []
    for hit in hits_block.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        doc: dict[str, Any] = {
            "_index": hit.get("_index") if isinstance(hit.get("_index"), str) else "",
            "_id": hit.get("_id") if isinstance(hit.get("_id"), str) else "",
        }
        score = hit.get("_score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            doc["_score"] = float(score)
        source = hit.get("_source") if isinstance(hit.get("_source"), dict) else {}
        doc["_source"] = source
        stamp = _timestamp(source, time_field)
        if stamp:
            doc["timestamp"] = stamp
        fields = hit.get("fields")
        if isinstance(fields, dict) and fields:
            doc["fields"] = fields
        documents.append(doc)
    return documents


def execute_msearch(ctx: ToolContext, url: str, index: str, query: str,
                    start_time: datetime | None, end_time: datetime | None,
                    limit: int, time_field: str, *, sort_format: str = "",
                    args: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Порт ``executeMSearch``: POST NDJSON в ``_msearch`` и разбор первого ответа."""
    payload = render_payload(index, build_query(query, start_time, end_time, limit,
                                                time_field, sort_format))
    resp = _util.grafana_request(
        ctx, "POST", url, json_payload=payload, args=args, what="executing request",
        extra_headers={"Content-Type": "application/x-ndjson"},
        accept_status=tuple(range(200, 600)))
    if resp.status == 200:
        raw = resp.body.decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise _util.ToolError(f"unmarshaling response: {exc}") from exc
        return documents_from_response(body, time_field)
    detail = resp.body.decode("utf-8", errors="replace")[:1024]
    raise _util.ToolError(
        f"elasticsearch API returned status code {resp.status}: {detail}")
