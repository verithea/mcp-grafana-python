"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена docs (домен Go AddDocsTools, 2 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация портирует ``tools/docs.go`` v2.7.0 и ``grafanadocs`` из
``mcp-doc-server v1.0.0``: индекс — ``llms-full.txt`` (продукты + записи),
поиск — токенизированный TF-IDF, страница — ``FetchDoc`` с allowlist и
очисткой markdown. Индекс и страницы берутся только по https; запросы в сеть
идут только при вызове инструмента. Внешние URL идут без Grafana-кредов
(``grafana_auth=False``). Глобальный кэш индекса и rate limiter Go-пакета
в этот порт не переносились.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import os
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from ..clients.transport import HttpTransport
from . import _grafanadocs_index as gd
from . import _docs_markdown as md
from . import _util  # noqa: E402

DOMAIN_GO = 'AddDocsTools'
MODULE = 'docs'

TOOL_COUNT = 2
GO_LOCATIONS = (
    'tools/docs.go' + ':' + '232',
    'tools/docs.go' + ':' + '162',
)

#: индекс документации по умолчанию (Go ``grafanadocs.DefaultIndexURL``)
DEFAULT_DOCS_INDEX_URL = "https://grafana.com/llms-full.txt"
#: потолок результатов поиска по умолчанию (Go ``Limit`` по умолчанию 5)
DEFAULT_SEARCH_LIMIT = 5
#: разрешённый хост страниц документации
DOCS_HOST = "grafana.com"
#: User-Agent внешних запросов документации (Go ``docsUserAgent``)
DOCS_USER_AGENT = "mcp-doc-server/0.1"
#: потолок размера страницы документации (Go ``maxBodyBytes``)
MAX_DOC_BYTES = 2 * 1024 * 1024


def docs_index_url() -> str:
    """``DOCS_INDEX_URL`` либо значение по умолчанию (Go ``defaultDocsIndexURL``)."""
    return os.environ.get("DOCS_INDEX_URL") or DEFAULT_DOCS_INDEX_URL


def fetch_url(ctx: ToolContext, url: str, what: str, *, accept: str = "") -> bytes:
    """GET внешнего URL документации без кредов Grafana.

    Разрешён только https (Go ``grafanadocs.LoadIndex``/``FetchDoc``);
    ``Accept`` и ``User-Agent`` задаются как в Go-пакете.
    """
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise _util.ToolError(
            f"{what}: rejected scheme {parts.scheme!r} (only https allowed)")
    headers = {"User-Agent": DOCS_USER_AGENT}
    if accept:
        headers["Accept"] = accept
    transport = HttpTransport(ctx.cfg)
    resp = transport.request("GET", url, org=0, extra_headers=headers,
                             raise_for_status=False, grafana_auth=False)
    if resp.status != 200:
        raise _util.ToolError(f"{what}: unexpected status {resp.status}")
    return resp.body


def load_index(ctx: ToolContext):
    """Загрузить и разобрать ``llms-full.txt`` (Go ``loadDocsIndex``)."""
    body = fetch_url(ctx, docs_index_url(), "load docs index")
    return gd.parse_index(body.decode("utf-8", errors="replace"))


def _ensure_md_suffix(url: str) -> str:
    """Добавить ``.md`` к пути страницы (Go ``ensureMDSuffix``)."""
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or parts.path
    if not path.endswith(".md"):
        path += ".md"
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def _validate_doc_url(url: str) -> None:
    """Allowlist страниц документации (Go ``checkAllowlist``)."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise _util.ToolError(
            f"fetch doc: rejected scheme {parts.scheme!r} (only https allowed)")
    if parts.netloc != DOCS_HOST:
        raise _util.ToolError(
            f"fetch doc: rejected host {parts.netloc!r} (only {DOCS_HOST} allowed)")
    if not (parts.path == "/docs" or parts.path.startswith("/docs/")):
        raise _util.ToolError(
            f"fetch doc: rejected path {parts.path!r} (must be under /docs/)")


def fetch_doc(ctx: ToolContext, url: str) -> str:
    """Скачать и очистить страницу документации (Go ``FetchDoc``)."""
    _validate_doc_url(url)
    doc_url = _ensure_md_suffix(url)
    _validate_doc_url(doc_url)
    body = fetch_url(ctx, doc_url, "fetch doc", accept="text/markdown")
    if len(body) > MAX_DOC_BYTES:
        body = body[:MAX_DOC_BYTES]
    return md.cleanup(body.decode("utf-8", errors="replace"))


def search_docs_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``searchDocs``: без запроса — перечень продуктов, с запросом — страницы."""
    index = load_index(ctx)
    query = str(args.get("query") or "")
    if query == "":
        products = [{"name": p.name, "count": p.count} for p in index.products]
        return _util.ok({"products": products}, args).to_mcp()

    product = str(args.get("product") or "")
    results = gd.search(index, query, product=product,
                        limit=int(args.get("limit") or 0))
    if not results:
        message = "No results found."
        if product:
            message += (" Try broadening the product filter or call search_docs "
                        "with no query to see available products.")
        else:
            message += " Try different search terms."
        return _util.ok({"message": message}, args).to_mcp()

    return _util.ok({"results": [{
        "title": e.title,
        "url": e.url,
        "description": e.description,
        "product": e.product,
    } for e in results]}, args).to_mcp()


def get_doc_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getDoc``: оглавление либо фрагмент страницы документации."""
    url = str(args.get("url") or "")
    markdown = fetch_doc(ctx, url)

    if args.get("outline_only"):
        headings = md.outline(markdown)
        return _util.ok({
            "url": url,
            "headings": [{"level": h.level, "text": h.text, "line": h.line}
                         for h in headings],
        }, args).to_mcp()

    section = str(args.get("section") or "")
    got = md.excerpt(markdown, section=section,
                     offset=int(args.get("offset") or 0),
                     limit=int(args.get("limit") or 0))
    if got.content == "" and section:
        raise _util.ToolError(
            f'section "{section}" not found; call get_doc with outline_only=true '
            f"to see available headings")
    return _util.ok({
        "url": url,
        "content": got.content,
        "total_lines": got.total,
        "returned_range": [got.start, got.end],
    }, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "searchDocs": search_docs_handler,
    "getDoc": get_doc_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
