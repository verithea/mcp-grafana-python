"""Моки HTTP-уровня: запись запросов и подмена ответов (без сети).

``FakeOpener`` подходит на место ``clients.transport.Opener``: транспорт ядра
использует его вместо ``StdlibOpener``, и ни один реальный сокет не открывается.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from ..clients.transport import HttpResponse


@dataclass
class RecordedRequest:
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | None = None


Responder = Callable[[RecordedRequest], HttpResponse]


class FakeOpener:
    """Записывает запросы и отдаёт ответы по функции-респондеру."""

    def __init__(self, responder: Responder | None = None) -> None:
        self.requests: list[RecordedRequest] = []
        self._responder: Responder = responder or (lambda req: HttpResponse(200, {}, b"{}", req.url))

    def request(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float
    ) -> HttpResponse:
        rec = RecordedRequest(method=method, url=url, headers=dict(headers), body=body)
        self.requests.append(rec)
        return self._responder(rec)


class MockTransport:
    """Обёртка: транспорт ядра на ``FakeOpener`` для тестов инструментов."""

    def __init__(self, cfg, responder: Responder | None = None) -> None:
        from ..clients.transport import HttpTransport

        self.opener = FakeOpener(responder)
        self.transport = HttpTransport(cfg, opener=self.opener)

    @property
    def requests(self) -> list[RecordedRequest]:
        return self.opener.requests
