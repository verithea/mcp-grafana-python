"""Порт grafanadocs (Go mcp-doc-server v1.0.0): парсинг llms-full.txt и поиск."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

SKIP_PRODUCTS = frozenset({"Documentation home", "Copyright notice"})

_PRODUCT_HEADER = re.compile(r"^## (.+)$")
_ENTRY_LINE = re.compile(r"^- \[([^\]]+)\]\(([^)]+)\)(?::\s*(.*))?$")

_URL_PREFIX = "https://grafana.com/"
_BOM = "\ufeff"


@dataclass(frozen=True)
class Entry:
    title: str
    url: str
    description: str
    product: str


@dataclass(frozen=True)
class Product:
    name: str
    count: int


@dataclass
class Index:
    entries: list[Entry]
    products: list[Product]
    idf: dict[str, float]


def tokenize(text: str) -> list[str]:
    lowered = text.lower()
    words: list[str] = []
    buf: list[str] = []
    for ch in lowered:
        if ch.isalnum():
            buf.append(ch)
        elif buf:
            if len(buf) >= 2:
                words.append("".join(buf))
            buf = []
    if len(buf) >= 2:
        words.append("".join(buf))
    return words


def word_set(text: str) -> set[str]:
    lowered = text.lower()
    words: set[str] = set()
    buf: list[str] = []
    for ch in lowered:
        if ch.isalnum():
            buf.append(ch)
        elif buf:
            words.add("".join(buf))
            buf = []
    if buf:
        words.add("".join(buf))
    return words


def build_idf(entries: list[Entry]) -> dict[str, float]:
    if not entries:
        return {}
    doc_count = len(entries)
    df: dict[str, int] = {}
    for entry in entries:
        for token in set(tokenize(entry.title + " " + entry.description)):
            df[token] = df.get(token, 0) + 1
    return {token: math.log(doc_count / count) for token, count in df.items()}


def _strip_suffix(name: str, suffix: str) -> str:
    if name.endswith(suffix):
        return name[: -len(suffix)]
    return name


def parse_index(text: str) -> Index:
    lines = text.splitlines()
    if lines and lines[0].startswith(_BOM):
        lines[0] = lines[0][1:]

    entries: list[Entry] = []
    products: list[Product] = []
    current: str | None = None
    count = 0

    for line in lines:
        m = _PRODUCT_HEADER.match(line)
        if m:
            if current is not None and current not in SKIP_PRODUCTS:
                products.append(Product(current, count))
            name = _strip_suffix(m.group(1), " documentation")
            name = _strip_suffix(name, " Documentation")
            current = name
            count = 0
            continue
        m = _ENTRY_LINE.match(line)
        if m and current is not None and current not in SKIP_PRODUCTS:
            url = m.group(2)
            if not url.startswith(_URL_PREFIX):
                continue
            entries.append(Entry(m.group(1), url, m.group(3) or "", current))
            count += 1

    if current is not None and current not in SKIP_PRODUCTS:
        products.append(Product(current, count))

    return Index(entries=entries, products=products, idf=build_idf(entries))


def _product_candidates(index: Index) -> list[str]:
    return [product.name for product in index.products]


def _match_products(index: Index, filt: str) -> set[str]:
    names = _product_candidates(index)
    exact = {n for n in names if n.lower() == filt}
    if exact:
        return exact
    prefix = {n for n in names if n.lower().startswith(filt)}
    if prefix:
        return prefix
    return {n for n in names if filt in n.lower()}


def search(
    index: Index,
    query: str,
    *,
    product: str = "",
    limit: int = 0,
) -> list[Entry]:
    if limit <= 0:
        limit = 5
    tokens = tokenize(query)
    if not tokens:
        return []
    query_lower = query.lower()

    allowed: set[str] | None = None
    filt = product.strip().lower()
    if filt:
        allowed = _match_products(index, filt)
        if not allowed:
            return []

    scored: list[tuple[Entry, int]] = []
    for entry in index.entries:
        if allowed is not None and entry.product not in allowed:
            continue
        title_words = word_set(entry.title)
        desc_words = word_set(entry.description)
        total = 0.0
        matched = 0
        for token in tokens:
            weight = index.idf.get(token, 0.0) or 1.0
            if token in title_words:
                total += 3 * weight
                matched += 1
            elif token in desc_words:
                total += 1 * weight
                matched += 1
        if total == 0:
            continue
        if matched == len(tokens) and len(tokens) > 1:
            total *= 1.5
        if len(tokens) > 1 and query_lower in entry.title.lower():
            total *= 2
        score = int(total * 100)
        if score > 0:
            scored.append((entry, score))

    scored.sort(key=lambda pair: -pair[1])
    return [entry for entry, _ in scored[:limit]]
