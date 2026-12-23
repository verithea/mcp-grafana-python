"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена plugin (домен Go AddPluginTools, 3 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/plugins.go`` — установлен ли плагин
(``GET /api/plugins/<id>/settings``; 404 → ``installed=false`` с подсказкой) и
поиск по каталогу grafana.com (``GET https://grafana.com/api/plugins``, без
кредов Grafana, сортировка по подписи: grafana → commercial → community).
``install_plugin`` — write-инструмент, в порте не реализован (заглушка).

Исключение allowlist открыто: каталог — внешний сервис grafana.com. Источник
добавляется в allowlist решением владельца списка; до этого вызов падает
доменной ошибкой, а не тихо ходит в сеть.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import json
from typing import Any, Callable
from urllib.parse import quote

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddPluginTools'
MODULE = 'plugin'

TOOL_COUNT = 3
GO_LOCATIONS = (
    'tools/plugins.go' + ':' + '124',
    'tools/plugins.go' + ':' + '257',
    'tools/plugins.go' + ':' + '426',
)

#: база каталога плагинов grafana.com (Go ``grafanaComCatalogURL``)
GRAFANA_COM_CATALOG_URL = "https://grafana.com/api/plugins"
#: потолок результатов поиска (Go ``limit := 10``)
SEARCH_LIMIT = 10


def get_plugin_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getPlugin``: установлен ли плагин и его реквизиты."""
    cfg = ctx.cfg
    if not (cfg.url or "").strip():
        raise _util.ToolError("grafana URL is not configured")
    plugin_id = str(args.get("pluginId") or "").strip()
    if not plugin_id:
        raise _util.ToolError("plugin ID is required")
    path = f"/api/plugins/{quote(plugin_id, safe='')}/settings"
    resp = _util.grafana_request(ctx, "GET", path, args=args,
                                 what="get plugin settings", accept_status=(404,))
    if resp.status == 404:
        # подсказка Go: установить плагин отдельным инструментом
        return _util.ok({
            "installed": False,
            "pluginId": plugin_id,
            "suggestion": "Install the plugin using install_plugin.",
        }, args).to_mcp()
    if resp.status != 200:
        raise _util.ToolError(f"get plugin settings: unexpected status {resp.status}")
    settings = _util.json_body(resp)
    if not isinstance(settings, dict):
        raise _util.ToolError("get plugin settings: parse response: ответ не объект JSON")
    info = settings.get("info") if isinstance(settings.get("info"), dict) else {}
    payload: dict[str, Any] = {
        "installed": True,
        "pluginId": settings.get("id") or "",
        "name": settings.get("name") or "",
        "version": info.get("version") or "",
        "type": settings.get("type") or "",
        "enabled": bool(settings.get("enabled")),
    }
    # omitempty Go: пустые строки в ответ не попадают
    payload = {k: v for k, v in payload.items()
               if not (isinstance(v, str) and v == "")}
    return _util.ok(payload, args).to_mcp()


# --- каталог grafana.com -----------------------------------------------------


def signature_priority(signature: str) -> int:
    """Порт ``signaturePriority``: grafana → commercial → community → прочее."""
    return {"grafana": 0, "commercial": 1, "community": 2}.get(signature, 3)


def plugin_matches_query(plugin: dict[str, Any], query: str) -> bool:
    """Порт ``pluginMatchesQuery``: имя, slug, описание, ключевые слова."""
    for field in ("name", "slug", "description"):
        if query in str(plugin.get(field) or "").lower():
            return True
    for keyword in plugin.get("keywords") or []:
        if query in str(keyword).lower():
            return True
    return False


def plugin_warnings(plugin: dict[str, Any]) -> list[str]:
    """Порт блока warnings ``searchPlugins``."""
    warnings: list[str] = []
    if plugin.get("status") == "enterprise":
        warnings.append("Requires a Grafana Enterprise license")
    if plugin.get("signatureType") == "private":
        warnings.append("Private plugin: may not be publicly available for installation")
    if plugin.get("angularDetected"):
        warnings.append("Uses Angular (being phased out in Grafana; prefer alternatives)")
    return warnings


def search_plugins_in(catalog: Any, query: str) -> dict[str, Any]:
    """Отбор/сортировка/срез каталога — чистая часть ``searchPlugins``."""
    items = catalog.get("items") if isinstance(catalog, dict) else None
    matched = [p for p in (items or [])
               if isinstance(p, dict) and plugin_matches_query(p, query)]
    matched.sort(key=lambda p: (signature_priority(str(p.get("signatureType") or "")),
                                -float(p.get("popularity") or 0.0)))
    total = len(matched)
    results: list[dict[str, Any]] = []
    for plugin in matched[:SEARCH_LIMIT]:
        item: dict[str, Any] = {
            "pluginId": plugin.get("slug") or "",
            "name": plugin.get("name") or "",
            "orgName": plugin.get("orgName") or "",
            "type": plugin.get("typeCode") or "",
            "version": plugin.get("version") or "",
            "signatureType": plugin.get("signatureType") or "",
        }
        if plugin.get("description"):
            item["description"] = plugin["description"]
        warnings = plugin_warnings(plugin)
        if warnings:
            item["warnings"] = warnings
        results.append(item)
    payload: dict[str, Any] = {"results": results, "total": total}
    if total > SEARCH_LIMIT:
        payload["note"] = (f"Showing top {SEARCH_LIMIT} of {total} matching plugins. "
                           f"Use a more specific query to narrow results.")
    return payload


def fetch_catalog(ctx: ToolContext) -> Any:
    """GET каталога grafana.com без кредов Grafana (Go ``ProxyOnlyTransport``).

    SOCKS5-прокси конфигурации, если задан, учитывается транспортом ядра;
    заголовки аутентификации Grafana в сторонний сервис не добавляются
    (``absolute_request`` без аргумента ``args`` кладёт только org-заголовок —
    поэтому здесь вызывается транспорт напрямую с пустыми доп. заголовками).
    """
    from ..clients.transport import HttpTransport

    transport = HttpTransport(ctx.cfg)
    resp = transport.request("GET", GRAFANA_COM_CATALOG_URL, org=0,
                             extra_headers={}, raise_for_status=False,
                             grafana_auth=False)
    if resp.status != 200:
        raise _util.ToolError(f"fetch plugin catalog: unexpected status {resp.status}")
    try:
        return json.loads(resp.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError) as exc:
        raise _util.ToolError(f"decode catalog: {exc}") from exc


def search_plugins_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``searchPlugins``: поиск по каталогу grafana.com с сортировкой по подписи."""
    query = str(args.get("query") or "").strip().lower()
    if not query:
        raise _util.ToolError("query is required")
    return _util.ok(search_plugins_in(fetch_catalog(ctx), query), args).to_mcp()


def _plugin_suggestion(plugin_type: str) -> str:
    return {"datasource": "Configure a new data source for the plugin.",
            "panel": "Add a panel using this visualization to a dashboard.",
            "app": "Enable and configure the app plugin."}.get(plugin_type, "")


def install_plugin_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``installPlugin``: без version — подтверждение/последняя версия, с version — установка."""
    plugin_id = str(args.get("pluginId") or "").strip()
    if not plugin_id:
        raise _util.ToolError("plugin ID is required")
    version = str(args.get("version") or "").strip()
    if not version:
        result: dict[str, Any] = {"pluginId": plugin_id,
                                  "confirmationRequired": True}
        try:
            catalog = fetch_catalog(ctx)
            items = catalog.get("items") if isinstance(catalog, dict) else []
            latest = next((str(p.get("version") or "") for p in (items or [])
                           if isinstance(p, dict) and p.get("slug") == plugin_id), "")
            if latest:
                result["latestVersion"] = latest
                result["message"] = (
                    f"The latest available version of {plugin_id} is {latest}. "
                    f"Ask the user whether to install this version or a specific one, "
                    f"then call install_plugin again with the chosen version.")
            else:
                result["message"] = (
                    f"{plugin_id} was not found in the Grafana plugin catalog. "
                    f"Verify the plugin ID is correct with the user.")
        except _util.ToolError:
            result["message"] = (
                f"Could not fetch the latest version for {plugin_id} from the Grafana "
                f"plugin catalog. Ask the user to provide a specific version, then call "
                f"install_plugin again with the chosen version.")
        return _util.ok(result, args).to_mcp()
    resp = _util.grafana_request(
        ctx, "POST", f"/api/plugins/{quote(plugin_id, safe='')}/install",
        json_payload={"version": version}, args=args, what="install plugin")
    if resp.status != 200:
        raise _util.ToolError(f"install plugin: unexpected status {resp.status}: "
                              f"{resp.body.decode('utf-8', 'replace')}")
    suggestion = ""
    try:
        settings = _util.json_body(_util.grafana_request(
            ctx, "GET", f"/api/plugins/{quote(plugin_id, safe='')}/settings",
            args=args, what="plugin settings", accept_status=(404,)))
        if isinstance(settings, dict):
            suggestion = _plugin_suggestion(str(settings.get("type") or ""))
    except _util.ToolError:
        pass
    payload: dict[str, Any] = {
        "pluginId": plugin_id,
        "message": "Plugin installed successfully. Grafana may need to be restarted "
                   "for the plugin to become active.",
    }
    if suggestion:
        payload["suggestion"] = suggestion
    return _util.ok(payload, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "getPlugin": get_plugin_handler,
    "installPlugin": install_plugin_handler,
    "searchPlugins": search_plugins_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику).

    Заглушку ``install_plugin`` ставит обёртка ``_util.register_impls``
    (канон ``dmo``/``plain``); в ``ro`` инструмента нет вовсе.
    """
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
