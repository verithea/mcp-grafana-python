"""Реестр MCP resources: список и чтение без сети/ФС в рантайме."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..core.errors import SchemaError


class ResourceNotFound(SchemaError):
    """Неизвестный URI — JSON-RPC -32602."""


@dataclass(frozen=True)
class Resource:
    """Метаданные ресурса; тело грузится лениво (большие HTML/JS)."""

    uri: str
    name: str
    title: str
    description: str
    mime_type: str
    size: int
    loader: Callable[[], str] = field(repr=False, compare=False)
    meta: dict[str, Any] | None = None
    annotations: dict[str, Any] | None = None
    cacheable: dict[str, Any] | None = None

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "uri": self.uri,
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "mimeType": self.mime_type,
            "size": self.size,
        }
        if self.meta:
            out["_meta"] = dict(self.meta)
        if self.annotations:
            out["annotations"] = dict(self.annotations)
        return out

    def contents(self) -> dict[str, Any]:
        item: dict[str, Any] = {"uri": self.uri, "mimeType": self.mime_type,
                                "text": self.loader()}
        if self.meta:
            item["_meta"] = dict(self.meta)
        out: dict[str, Any] = {"contents": [item]}
        if self.cacheable:
            out["cacheable"] = dict(self.cacheable)
        return out


class ResourceRegistry:
    """Регистрация и выдача статических ресурсов."""

    def __init__(self) -> None:
        self._items: dict[str, Resource] = {}

    def register(self, resource: Resource) -> None:
        if resource.uri in self._items:
            raise ValueError(f"resource already registered: {resource.uri}")
        self._items[resource.uri] = resource

    def list(self) -> dict[str, Any]:
        return {"resources": [r.public() for r in self._items.values()]}

    def read(self, uri: str) -> dict[str, Any]:
        resource = self._items.get(uri)
        if resource is None:
            raise ResourceNotFound(f"unknown resource: {uri}")
        return resource.contents()

    def uris(self) -> list[str]:
        return list(self._items)
