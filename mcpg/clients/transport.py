"""HTTP-транспорт порта на стандартной библиотеке (``http.client``).

Единственная точка, где выполняется сетевой запрос. Реализованы правила ядра:
    * заголовки аутентификации к Grafana (api-key/basic) — из ``core.auth``;
    * org-заголовок — из ``core.orgid``;
    * TLS — из ``core.tls`` (skip-verify только явно);
    * redirect-guard — ручное следование редиректам с проверкой origin
      (``core.redirect_guard``): http.client не следует редиректам сам, поэтому
      проверка не обходится;
    * таймауты и лимит тела ответа;
    * токен вызывающего (caller-auth) сюда не попадает никогда.

``opener`` — точка подмены для тестов/моков: любой объект с методом
``request(method, url, headers, body, timeout) -> HttpResponse``.
"""
from __future__ import annotations

import http.client
import json
import ssl
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

from ..core import auth, orgid
from ..core.config import Config
from ..core.errors import BackendError, NetworkError
from ..core.redirect_guard import check_redirect
from ..core.tls import TLSSettings

MAX_REDIRECTS = 5


class TransportError(NetworkError):
    """Транспортная ошибка клиента."""


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    url: str = ""

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8") or "null")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackendError(
                f"ответ не является JSON ({self.status})", status=self.status
            ) from exc

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class Opener(Protocol):
    def request(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float
    ) -> HttpResponse: ...


class StdlibOpener:
    """Реальный сетевой opener на ``http.client``."""

    def __init__(self, tls: TLSSettings | None = None) -> None:
        self._tls = tls or TLSSettings()
        self._ctx: ssl.SSLContext | None = None

    def _context(self) -> ssl.SSLContext:
        if self._ctx is None:
            self._ctx = self._tls.context()
        return self._ctx

    def request(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float
    ) -> HttpResponse:
        parts = urlsplit(url)
        if parts.scheme == "https":
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                parts.hostname or "", parts.port or 443, timeout=timeout, context=self._context()
            )
        elif parts.scheme == "http":
            conn = http.client.HTTPConnection(parts.hostname or "", parts.port or 80, timeout=timeout)
        else:
            raise TransportError(f"неподдерживаемая схема URL: {parts.scheme}")
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            return HttpResponse(
                status=resp.status,
                headers={k.lower(): v for k, v in resp.getheaders()},
                body=data,
                url=url,
            )
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            raise TransportError(f"сетевой запрос не выполнен: {type(exc).__name__}") from exc
        finally:
            conn.close()


class HttpTransport:
    """Клиентский транспорт с правилами ядра; сеть — только здесь."""

    def __init__(self, cfg: Config, opener: Opener | None = None) -> None:
        self.cfg = cfg
        self._opener: Opener = opener or StdlibOpener(TLSSettings.from_config(cfg))

    def build_headers(self, org: int, extra: dict[str, str] | None = None,
                      *, grafana_auth: bool = True) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": "mcpg/0.1",
        }
        if grafana_auth:
            headers.update(auth.grafana_auth_headers(self.cfg))
            headers.update(orgid.org_header(self.cfg, org))
        if extra:
            headers.update(extra)
        return headers

    def request(
        self,
        method: str,
        path_or_url: str,
        *,
        org: int | None = None,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        extra_headers: dict[str, str] | None = None,
        raise_for_status: bool = True,
        grafana_auth: bool = True,
    ) -> HttpResponse:
        """Выполнить запрос к Grafana с учётом redirect-guard и кодов ошибок.

        ``raise_for_status=False`` — вернуть не-2xx как есть (нужно универсальному
        ``grafana_api_request``: инструмент отдаёт ``{status, data}``).
        ``grafana_auth=False`` — не добавлять Authorization/X-Grafana-Org-Id
        (для внешних URL, например docs/plugin-каталога).
        """
        org_id = self.cfg.org_id if org is None else org
        url = self._absolute(path_or_url, params)
        body: bytes | None = None
        extra = dict(extra_headers or {})
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            extra.setdefault("Content-Type", "application/json")
        headers = self.build_headers(org_id, extra, grafana_auth=grafana_auth)
        for _ in range(MAX_REDIRECTS + 1):
            resp = self._opener.request(method, url, headers, body, self.cfg.request_timeout_s)
            if resp.status in (301, 302, 303, 307, 308):
                location = resp.headers.get("location", "")
                if not location:
                    raise BackendError("редирект без Location", status=resp.status)
                next_url = urljoin(url, location)
                check_redirect(
                    url,
                    next_url,
                    allow_cross_origin=self.cfg.allow_cross_origin_redirects,
                )
                url = next_url
                if resp.status == 303:
                    method, body = "GET", None
                continue
            if resp.status >= 400:
                if not raise_for_status:
                    return resp
                raise BackendError(
                    f"Grafana вернула {resp.status}: {resp.text()[:500]}",
                    status=resp.status,
                    detail={"url_path": urlsplit(url).path},
                )
            if len(resp.body) > self.cfg.max_body_bytes:
                raise BackendError(
                    f"тело ответа превышает лимит {self.cfg.max_body_bytes} Б", status=resp.status
                )
            return resp
        raise BackendError(f"превышено число редиректов ({MAX_REDIRECTS})")

    def get_json(self, path: str, **kw: Any) -> Any:
        return self.request("GET", path, **kw).json()

    def _absolute(self, path_or_url: str, params: dict[str, Any] | list | tuple | None) -> str:
        from urllib.parse import urlencode

        if path_or_url.startswith(("http://", "https://")):
            url = path_or_url
        else:
            url = self.cfg.url.rstrip("/") + "/" + path_or_url.lstrip("/")
        if params:
            # списком пар передаются повторяющиеся параметры (OnCall ``label``,
            # Agent Observability ``tag``): Go использует ``query.Add``, словарь
            # это выразить не может — см. ``_util.absolute_request``.
            if isinstance(params, (list, tuple)):
                clean_pairs = [(k, v) for k, v in params if v is not None]
                if clean_pairs:
                    sep = "&" if "?" in url else "?"
                    url = url + sep + urlencode(clean_pairs, doseq=True)
                return url
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                sep = "&" if "?" in url else "?"
                url = url + sep + urlencode(clean, doseq=True)
        return url
