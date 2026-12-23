"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена rendering (домен Go AddRenderingTools, 1 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/rendering.go`` — рендер панели/дашборда/Explore в PNG
через Grafana Image Renderer. Адрес собирается тем же правилом, что в Go
(``buildRenderURL``: ``/render/d-solo/<uid>?panelId=…``, ``/render/d/<uid>``,
``/render/dashboard/provisioning/<repo>/preview/<path>``, ``/render/explore``).
Ответ — картинка: MCP-конверт получает элемент ``image`` с base64 (SDK Go
кодирует ``[]byte`` так же) и текстом-метаданными, поэтому ``content[0]``
остаётся текстовым JSON, как у остальных инструментов порта.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import base64
from typing import Any, Callable
from urllib.parse import quote, urlencode

from .registry import ToolRegistry

from ..core.context import ToolContext  # noqa: E402
from . import _util  # noqa: E402
from .navigation import build_dashboard_target_url, validate_repo_path, validate_repo_slug

DOMAIN_GO = 'AddRenderingTools'
MODULE = 'rendering'

TOOL_COUNT = 2
GO_LOCATIONS = (
    'tools/rendering.go' + ':' + '485',
)

#: размеры и потолки рендера (Go ``maxRenderDimension``)
MAX_RENDER_DIMENSION = 3000
DEFAULT_WIDTH = 1000
DEFAULT_HEIGHT = 500
EXPLORE_HEIGHT = 1000
#: текст Go при 404 от рендерера
RENDERER_MISSING = ("image renderer not available. Ensure the Grafana Image Renderer "
                    "service is installed and configured. See "
                    "https://grafana.com/docs/grafana/latest/setup-grafana/image-rendering/")


def _string_values(raw: Any) -> list[str]:
    """``StringOrSlice``: строка или список строк (как в схеме Go)."""
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, (list, tuple)):
        return [str(item) for item in raw]
    return []


def _escaped_path(path: str) -> str:
    """``url.URL{Path: …}.EscapedPath()``: разрезделители ``/`` сохраняются."""
    return "/".join(quote(segment, safe="") for segment in path.lstrip("/").split("/"))


def build_render_url(base_url: str, org_id: int, args: dict[str, Any]) -> str:
    """Порт ``buildRenderURL``: путь рендера, размеры, масштаб, время, переменные."""
    uid = str(args.get("dashboardUid") or "")
    preview = args.get("provisioningPreview") if isinstance(args.get("provisioningPreview"), dict) else None
    explore = args.get("explore") if isinstance(args.get("explore"), dict) else None
    sources = sum(1 for flag in (bool(uid), preview is not None, explore is not None) if flag)
    if sources > 1:
        raise _util.ToolError("dashboardUid, provisioningPreview and explore are mutually "
                              "exclusive; pass exactly one")
    if sources == 0:
        raise _util.ToolError("one of dashboardUid, provisioningPreview or explore must be set")
    panel_id = args.get("panelId")
    if explore is not None:
        if not str(explore.get("datasourceUid") or ""):
            raise _util.ToolError("explore.datasourceUid is required")
        if panel_id is not None:
            raise _util.ToolError("panelId cannot be used with explore")
    if preview is not None:
        validate_repo_slug("provisioningPreview.repo", str(preview.get("repo") or ""))
        validate_repo_path("provisioningPreview.path", str(preview.get("path") or ""))

    base = (base_url or "").rstrip("/")
    params: list[tuple[str, str]] = []
    if explore is not None:
        render_path = "/render/explore"
        from .navigation import build_explore_panes_params

        panes = build_explore_panes_params({
            "datasourceUid": str(explore.get("datasourceUid") or ""),
            "queries": explore.get("queries") or [],
            "timeRange": args.get("timeRange"),
        })
        # строка запроса панелей идёт как есть (Go копирует url.Values по парам)
        from urllib.parse import parse_qsl

        params.extend(parse_qsl(panes, keep_blank_values=True))
        params.append(("forcePollingMode", "true"))
    elif preview is not None:
        render_path = ("/render/dashboard/provisioning/"
                       f"{quote(str(preview.get('repo') or ''), safe='')}/preview/"
                       f"{_escaped_path(str(preview.get('path') or ''))}")
        if preview.get("ref"):
            params.append(("ref", str(preview["ref"])))
        if panel_id is not None:
            params.append(("viewPanel", str(int(panel_id))))
    else:
        if panel_id is not None:
            render_path = f"/render/d-solo/{uid}"
            params.append(("panelId", str(int(panel_id))))
        else:
            render_path = f"/render/d/{uid}"

    width = DEFAULT_WIDTH
    height = EXPLORE_HEIGHT if explore is not None else DEFAULT_HEIGHT
    if args.get("width") is not None:
        width = min(int(args["width"]), MAX_RENDER_DIMENSION)
    if args.get("height") is not None:
        height = min(int(args["height"]), MAX_RENDER_DIMENSION)
    params.append(("width", str(width)))
    params.append(("height", str(height)))

    scale = 1
    if args.get("scale") is not None and 1 <= int(args["scale"]) <= 3:
        scale = int(args["scale"])
    params.append(("scale", str(scale)))

    time_range = args.get("timeRange") if isinstance(args.get("timeRange"), dict) else None
    if time_range is not None and explore is None:
        if time_range.get("from"):
            params.append(("from", str(time_range["from"])))
        if time_range.get("to"):
            params.append(("to", str(time_range["to"])))
    if args.get("theme"):
        params.append(("theme", str(args["theme"])))
    if explore is None:
        for key, values in (args.get("variables") or {}).items():
            params.extend((str(key), value) for value in _string_values(values))
    if org_id and org_id > 0:
        params.append(("targetOrgId", str(org_id)))
    params.append(("kiosk", "true"))
    query = urlencode(params, doseq=True)
    return f"{base}{render_path}?{query}"


def build_deeplink(base_url: str, args: dict[str, Any]) -> str:
    """Порт ``buildDashboardDeeplink``: ссылка на тот же вид, что и рендер."""
    base = (base_url or "").rstrip("/")
    if isinstance(args.get("explore"), dict):
        from .navigation import build_explore_panes_params

        explore = args["explore"]
        panes = build_explore_panes_params({
            "datasourceUid": str(explore.get("datasourceUid") or ""),
            "queries": explore.get("queries") or [],
            "timeRange": args.get("timeRange"),
        })
        return f"{base}/explore?{panes}"

    preview = args.get("provisioningPreview") if isinstance(args.get("provisioningPreview"), dict) else None
    target = build_dashboard_target_url(
        base, str(args.get("dashboardUid") or "") or None,
        {"repo": str(preview.get("repo") or ""), "path": str(preview.get("path") or ""),
         "ref": str(preview.get("ref") or "")} if preview else None)
    extra: list[tuple[str, str]] = []
    if args.get("panelId") is not None:
        extra.append(("viewPanel", str(int(args["panelId"]))))
    time_range = args.get("timeRange") if isinstance(args.get("timeRange"), dict) else None
    if time_range is not None:
        from .navigation import to_grafana_time_param

        if time_range.get("from"):
            extra.append(("from", to_grafana_time_param(str(time_range["from"]))))
        if time_range.get("to"):
            extra.append(("to", to_grafana_time_param(str(time_range["to"]))))
    for key, values in (args.get("variables") or {}).items():
        extra.extend((str(key), value) for value in _string_values(values))
    if not extra:
        return target
    separator = "&" if "?" in target else "?"
    return target + separator + urlencode(extra, doseq=True)


def render_timeout(args: dict[str, Any]) -> float:
    """Таймаут рендера: 60 с по умолчанию, потолок 120 с (Go ``renderTimeout``)."""
    value = args.get("timeout")
    if value is None or int(value) <= 0:
        return 60.0
    return float(min(int(value), 120))


_VIZ_CACHE: dict[str, Any] = {}


def _viz_data() -> tuple[dict, dict]:
    """chart-types.json и chart-options.json из пакета (снимок viz-contract v1.25.0)."""
    if not _VIZ_CACHE:
        import json as _json
        import os as _os

        base = _os.path.join(_os.path.dirname(_os.path.dirname(__file__)), "data")
        with open(_os.path.join(base, "chart-types.json"), encoding="utf-8") as fh:
            charts = {c["name"]: c for c in _json.load(fh)["charts"]}
        with open(_os.path.join(base, "chart-options.json"), encoding="utf-8") as fh:
            options = _json.load(fh)["charts"]
        _VIZ_CACHE["charts"] = charts
        _VIZ_CACHE["options"] = options
    return _VIZ_CACHE["charts"], _VIZ_CACHE["options"]


def _compact(value: Any) -> str:
    import json as _json

    return _json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _option_type_text(schema: dict[str, Any]) -> str:
    """Порт ``optionTypeText``: тип опции для текста get_chart_options."""
    if "anyOf" in schema:
        return " | ".join(_option_type_text(x) for x in schema["anyOf"])
    if "const" in schema:
        return _compact(schema["const"])
    if "enum" in schema:
        return " | ".join(_compact(x) for x in schema["enum"])
    typ = schema.get("type")
    if isinstance(typ, list):
        return " | ".join(_type_text_one(t, schema) for t in typ)
    if isinstance(typ, str):
        return _type_text_one(typ, schema)
    return _compact(schema)


def _type_text_one(typ: str, schema: dict[str, Any]) -> str:
    if typ in ("boolean", "string", "null"):
        return typ
    if typ in ("integer", "number"):
        lo, hi = schema.get("minimum"), schema.get("maximum")
        if lo is not None and hi is not None:
            return f"{typ} {_compact(lo)}..{_compact(hi)}"
        if lo is not None:
            return f"{typ} >={_compact(lo)}"
        if hi is not None:
            return f"{typ} <={_compact(hi)}"
        return typ
    if typ == "array" and schema.get("items") is not None:
        return "array of " + _option_type_text(schema["items"])
    if typ == "object" and isinstance(schema.get("properties"), dict):
        required = set(schema.get("required") or [])
        parts = []
        for name in sorted(schema["properties"]):
            optional = "" if name in required else "?"
            parts.append(f"{name}{optional}: {_option_type_text(schema['properties'][name])}")
        return "{" + ", ".join(parts) + "}"
    return _compact(schema)


def _chart_options_text(chart: dict[str, Any], options: dict[str, Any],
                        advanced: bool) -> str:
    lines = [f"Options of {chart['name']}. It needs {chart.get('dataShape', '')}. "
             f"Set them in options."]
    hidden = 0
    lists = options.get(chart["name"], {})

    def add(items: list[dict[str, Any]]) -> None:
        nonlocal hidden
        for item in items:
            if item.get("tier") == "advanced" and not advanced:
                hidden += 1
                continue
            line = item["path"] + ": " + _option_type_text(item.get("schema") or {})
            if item.get("default") is not None:
                line += " = " + _compact(item["default"])
            lines.append(line + " // " + item.get("description", ""))

    add(lists.get("options") or [])
    lines.append(f"Field options of {chart['name']}. Set them in fieldConfig.defaults "
                 f"for all fields, or in the properties of an override.")
    add(lists.get("fieldConfig") or [])
    lines.append('An override is {"matcher":{"id":"byName"|"byFrameRefID",'
                 '"options":"<name or refId>"},"properties":[{"id":"<path>",'
                 '"value":<value>}]}.')
    if hidden:
        lines.append(f"Advanced options not listed: {hidden}. Set advanced to true "
                     f"to list them.")
    return "\n".join(lines)


def get_chart_options_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getChartOptions``: текст опций графика из снимка viz-contract."""
    chart_name = str(args.get("type") or "")
    charts, options = _viz_data()
    chart = charts.get(chart_name)
    if chart is None:
        raise _util.ToolError(
            f"{chart_name} is not a chart. The charts are: {', '.join(sorted(charts))}.")
    text = _chart_options_text(chart, options, bool(args.get("advanced")))
    return {"content": [{"type": "text", "text": text}], "isError": False}


def get_panel_image_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``getPanelImage``: PNG через рендерер, ошибки — дословно Go."""
    base = (ctx.cfg.url or "").strip()
    if not base:
        raise _util.ToolError("grafana URL not configured. Please set GRAFANA_URL "
                              "environment variable")
    try:
        url = build_render_url(base, int(ctx.org_id or 0), args)
    except _util.ToolError as exc:
        raise _util.ToolError(f"failed to build render URL: {exc}") from exc
    resp = _util.absolute_request(ctx, "GET", url, args=args, what="failed to fetch panel image",
                                  extra_headers={"Accept": "image/*"},
                                  accept_status=tuple(range(400, 600)))
    if resp.status == 404:
        raise _util.ToolError(RENDERER_MISSING)
    if resp.status != 200:
        detail = resp.body.decode("utf-8", errors="replace")[:1024]
        raise _util.ToolError(f"failed to render image: HTTP {resp.status} - {detail}")
    content_type = ""
    for key, value in (resp.headers or {}).items():
        if key.lower() == "content-type":
            content_type = str(value)
    mime = content_type.split(";")[0].strip() or "image/png"
    deeplink = ""
    try:
        deeplink = build_deeplink(base, args)
    except _util.ToolError:
        deeplink = ""  # ссылка — необязательные метаданные (как в Go)
    payload: dict[str, Any] = {
        "image": base64.b64encode(resp.body).decode("ascii"),
        "mimeType": mime,
        "bytes": len(resp.body),
        "url": url,
    }
    if deeplink:
        payload["deeplink"] = deeplink
    result = _util.ok(payload, args).to_mcp()
    result["content"].append({"type": "image", "data": payload["image"], "mimeType": mime})
    if deeplink:
        result["structuredContent"] = {"deeplink": deeplink}
    return result


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "getPanelImage": get_panel_image_handler,
    "getChartOptions": get_chart_options_handler,
}


def _register_save_chart() -> None:
    """save_chart/render_grafana_app живут в charts/app; домен — rendering."""
    from ..charts.save_chart import save_chart_handler
    from .app import render_grafana_app_handler
    HANDLERS["saveChart"] = save_chart_handler
    HANDLERS["renderGrafanaApp"] = render_grafana_app_handler


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
    from .app import APP_URI
    for tool in registry.all():
        if (tool.contract.go_handler or "") == "renderGrafanaApp":
            tool.meta = {"ui": {"resourceUri": APP_URI}}


_register_save_chart()


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
