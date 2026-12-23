"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.

Модуль домена navigation (домен Go AddNavigationTools, 1 инструментов).
Объявления ссылаются на контракты SDD по имени (mcpg_spec); схем в коде нет.

Реализация: порт ``tools/navigation.go`` — ``generateDeeplinkWithMode`` в режиме
«write-инструменты выключены» (``generateDeeplinkReadOnly``): ``shorten=true``
принимается, но игнорируется, полный deeplink возвращается (док. вендора
``docs/sources/configure/enable-and-disable-tools.md``: «In read-only mode,
``generate_deeplink`` ignores ``shorten=true`` and returns the full URL»).
Типы ссылок: ``dashboard`` (``/d/<uid>`` либо provisioning-preview),
``panel`` (``?viewPanel=<id>``), ``explore`` (состояние в ``panes`` для Grafana
≥ 10.2, иначе ``left``); затем ``timeRange`` и ``queryParams``.
"""
from __future__ import annotations

# страховка от конфликта имён: домен config не перекрывает mcpg.core.config
import importlib as _importlib
_importlib.import_module('mcpg.core.config')

import json
from datetime import datetime
from typing import Any, Callable
from urllib.parse import quote

from .registry import ToolRegistry

from ..core.config import Config  # noqa: E402  (после guard импорта)
from ..core.context import ToolContext  # noqa: E402
from ..core.url_validate import InvalidGrafanaURLError, validate_grafana_url  # noqa: E402
from . import _util  # noqa: E402

DOMAIN_GO = 'AddNavigationTools'
MODULE = 'navigation'

TOOL_COUNT = 1
GO_LOCATIONS = (
    'tools/navigation.go' + ':' + '314',
)

#: схема состояния Explore, которую читает Grafana 10.2+ (Go ``exploreSchemaVersion``)
EXPLORE_SCHEMA_VERSION = "1"
#: ключ единственной панели Explore-ссылки (Go ``explorePaneID``)
EXPLORE_PANE_ID = "a"
#: первая версия Grafana, читающая состояние Explore из ``panes``
EXPLORE_PANES_MIN_MAJOR = 10
EXPLORE_PANES_MIN_MINOR = 2


# --- базовый URL -------------------------------------------------------------


def grafana_base_url(ctx: ToolContext) -> str:
    """Базовый URL ссылки (Go ``grafanaBaseURLFromContext``).

    В Go приоритет у ``PublicURL`` из ``/api/frontend/settings``; в порте
    публичный URL не запрашивается (он стоил бы запроса на каждый вызов), и
    берётся сконфигурированный URL — Go делает так же, когда публичного нет.
    Проверка — та же, что у Go (``ValidateGrafanaURL``).
    """
    cfg: Config = ctx.cfg
    base_url = (cfg.url or "").rstrip("/")
    if not base_url:
        raise _util.ToolError(
            "grafana url not configured. Please set GRAFANA_URL environment variable")
    try:
        validate_grafana_url(base_url)
    except InvalidGrafanaURLError as exc:
        raise _util.ToolError(
            f"grafana url is invalid: {exc}. Please set GRAFANA_URL environment variable"
        ) from exc
    return base_url


# --- provisioning-preview ----------------------------------------------------


def validate_repo_slug(field_name: str, repo: str) -> None:
    """Порт ``validateRepoSlug`` (``tools/provisioning.go``)."""
    if repo == "":
        raise _util.ToolError(f"{field_name} is required")
    if "/" in repo or "\\" in repo:
        raise _util.ToolError(f"{field_name} must not contain path separators")
    if repo in (".", ".."):
        raise _util.ToolError(f"{field_name} must not be a relative-directory reference")


def validate_repo_path(field_name: str, path: str) -> None:
    """Порт ``validateRepoPath`` (``tools/provisioning.go``)."""
    if path == "":
        raise _util.ToolError(f"{field_name} is required")
    normalized = path.replace("\\", "/")
    if normalized.strip("/") == "":
        raise _util.ToolError(f"{field_name} must reference a file")
    for seg in normalized.split("/"):
        if seg in (".", ".."):
            raise _util.ToolError(
                f"{field_name} must not contain relative-directory segments")


def _escaped_path(path: str) -> str:
    """``(&url.URL{Path: …}).EscapedPath()`` — экранирование сегментов пути."""
    return quote(path, safe="/:@!$&'()*+,;=-._~")


def _url_values(pairs: list[tuple[str, str]]) -> str:
    """``url.Values.Encode()``: сортировка по ключу, ``+`` для пробела."""
    return "&".join(f"{quote(k, safe='')}={quote(v, safe='')}" for k, v in sorted(pairs))


def _append_query(url: str, encoded: str) -> str:
    if not encoded:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{encoded}"


def build_dashboard_target_url(base_url: str, dashboard_uid: Any,
                               preview: Any) -> str:
    """Порт ``buildDashboardTargetURL``: ровно одно из uid / preview."""
    has_uid = dashboard_uid is not None and str(dashboard_uid) != ""
    if has_uid and preview is not None:
        raise _util.ToolError(
            "dashboardUid and provisioningPreview are mutually exclusive; pass exactly one")
    if not has_uid and preview is None:
        raise _util.ToolError("either dashboardUid or provisioningPreview must be set")
    if has_uid:
        return f"{base_url}/d/{dashboard_uid}"
    if not isinstance(preview, dict):
        raise _util.ToolError("provisioningPreview must be an object")
    repo = str(preview.get("repo") or "")
    path = str(preview.get("path") or "")
    validate_repo_slug("provisioningPreview.repo", repo)
    validate_repo_path("provisioningPreview.path", path)
    escaped_path = _escaped_path(path.lstrip("/"))
    target = (f"{base_url}/dashboard/provisioning/{quote(repo, safe='')}"
              f"/preview/{escaped_path}")
    pairs: list[tuple[str, str]] = []
    ref = str(preview.get("ref") or "")
    if ref:
        pairs.append(("ref", ref))
    pr_url = str(preview.get("pullRequestUrl") or "")
    if pr_url:
        pairs.append(("pull_request_url", pr_url))
    if pairs:
        target += "?" + _url_values(pairs)
    return target


# --- время -------------------------------------------------------------------


def _leading_int(text: str) -> tuple[int, bool]:
    end = 0
    while end < len(text) and text[end].isdigit():
        end += 1
    if end == 0:
        return 0, False
    return int(text[:end]), True


def parse_major_minor(version: str) -> tuple[int, int, bool]:
    """Порт ``parseMajorMinor``: ``"10.2.3"`` → ``(10, 2, True)``."""
    text = (version or "").strip()
    if text.startswith("v"):
        text = text[1:]
    parts = text.split(".", 2)
    major, ok = _leading_int(parts[0])
    if not ok:
        return 0, 0, False
    if len(parts) < 2:
        return major, 0, True
    minor, ok = _leading_int(parts[1])
    if not ok:
        return 0, 0, False
    return major, minor, True


def supports_explore_panes(version: str) -> bool:
    """Порт ``supportsExplorePanes``: неизвестная версия считается 10.2+."""
    major, minor, ok = parse_major_minor(version)
    if not ok:
        return True
    if major != EXPLORE_PANES_MIN_MAJOR:
        return major > EXPLORE_PANES_MIN_MAJOR
    return minor >= EXPLORE_PANES_MIN_MINOR


def to_grafana_time_param(value: str) -> str:
    """Порт ``toGrafanaTimeParam``: epoch и ``now*`` как есть, RFC3339 → мс."""
    text = str(value)
    try:
        int(text)
        return text
    except ValueError:
        pass
    if text.startswith("now"):
        return text
    normalized = text
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    for parse in (_parse_rfc3339, _parse_rfc3339_nano):
        dt = parse(normalized)
        if dt is not None:
            return str(int(dt.timestamp() * 1000))
    return text


def _parse_rfc3339(text: str) -> datetime | None:
    """``time.RFC3339``: секунды с обязательно заданной зоной."""
    import re

    if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", text):
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


def _parse_rfc3339_nano(text: str) -> datetime | None:
    return _parse_rfc3339(text)


def explore_time_range(time_range: Any) -> dict[str, str] | None:
    """Порт ``exploreTimeRange``: ``{from,to}`` уже в формате Grafana."""
    if not isinstance(time_range, dict):
        return None
    obj: dict[str, str] = {}
    start = str(time_range.get("from") or "")
    end = str(time_range.get("to") or "")
    if start:
        obj["from"] = to_grafana_time_param(start)
    if end:
        obj["to"] = to_grafana_time_param(end)
    return obj or None


# --- состояние Explore -------------------------------------------------------


def build_explore_panes_params(args: dict[str, Any]) -> str:
    """Порт ``buildExplorePanesParams``: ``schemaVersion=1&panes={…}``."""
    datasource_uid = args.get("datasourceUid")
    pane: dict[str, Any] = {"datasource": datasource_uid}
    queries = args.get("queries") or []
    if isinstance(queries, list) and queries:
        enriched: list[dict[str, Any]] = []
        for query in queries:
            obj = dict(query) if isinstance(query, dict) else {}
            ref = obj.get("datasource")
            if "datasource" not in obj or ref is None or ref == "":
                obj["datasource"] = {"uid": datasource_uid}
            enriched.append(obj)
        pane["queries"] = enriched
    time_range = explore_time_range(args.get("timeRange"))
    if time_range is not None:
        pane["range"] = time_range
    panes_json = json.dumps({EXPLORE_PANE_ID: pane}, separators=(",", ":"))
    return _url_values([("schemaVersion", EXPLORE_SCHEMA_VERSION), ("panes", panes_json)])


def build_explore_left_params(args: dict[str, Any]) -> str:
    """Порт ``buildExploreLeftParams`` (Grafana < 10.2): ``left={…}``."""
    state: dict[str, Any] = {"datasource": args.get("datasourceUid")}
    queries = args.get("queries") or []
    if isinstance(queries, list) and queries:
        state["queries"] = queries
    time_range = explore_time_range(args.get("timeRange"))
    if time_range is not None:
        state["range"] = time_range
    left_json = json.dumps(state, separators=(",", ":"))
    return _url_values([("left", left_json)])


# --- построение ссылки -------------------------------------------------------


def generate_deeplink_with_mode(args: dict[str, Any], ctx: ToolContext, *,
                                allow_shorten: bool) -> str:
    """Порт ``generateDeeplinkWithMode``; в порте ``allow_shorten=False``.

    ``/api/short-urls`` — write-эндпоинт, поэтому его нет ни в профиле ``ro``, ни
    в каноне (``generate_deeplink`` помечен ``access=write``). ``allow_shorten``
    оставлен параметром, чтобы ветка «shorten запрошен, write выключен» была
    видна явно и не терялась при включении write-инструментов.
    """
    base_url = grafana_base_url(ctx)
    arg_time_range = args.get("timeRange")
    resource = str(args.get("resourceType") or "").lower()

    if resource == "dashboard":
        deeplink = build_dashboard_target_url(
            base_url, args.get("dashboardUid"), args.get("provisioningPreview"))
    elif resource == "panel":
        target = build_dashboard_target_url(
            base_url, args.get("dashboardUid"), args.get("provisioningPreview"))
        if args.get("panelId") is None:
            raise _util.ToolError("panelId is required for panel links")
        try:
            panel_id = int(args.get("panelId"))
        except (TypeError, ValueError) as exc:
            raise _util.ToolError(f"panelId must be an integer: {exc}") from exc
        separator = "&" if "?" in target else "?"
        deeplink = f"{target}{separator}viewPanel={panel_id}"
    elif resource == "explore":
        if args.get("datasourceUid") is None:
            raise _util.ToolError("datasourceUid is required for explore links")
        cfg: Config = ctx.cfg
        version = str(getattr(cfg, "grafana_version", "") or "")
        encoded = (build_explore_panes_params(args) if supports_explore_panes(version)
                   else build_explore_left_params(args))
        deeplink = f"{base_url}/explore?{encoded}"
        # время встроено в состояние Explore — общий блок времени не применяется
        arg_time_range = None
    else:
        raise _util.ToolError(
            f"unsupported resource type: {args.get('resourceType')}. "
            f"Supported types are: dashboard, panel, explore")

    if isinstance(arg_time_range, dict):
        pairs: list[tuple[str, str]] = []
        start = str(arg_time_range.get("from") or "")
        end = str(arg_time_range.get("to") or "")
        if start:
            pairs.append(("from", to_grafana_time_param(start)))
        if end:
            pairs.append(("to", to_grafana_time_param(end)))
        deeplink = _append_query(deeplink, _url_values(pairs))

    query_params = args.get("queryParams")
    if isinstance(query_params, dict) and query_params:
        deeplink = _append_query(
            deeplink, _url_values([(str(k), str(v)) for k, v in query_params.items()]))

    if not args.get("shorten"):
        return deeplink
    if not allow_shorten:
        # Go: DebugContext «shorten requested while write tools are disabled» и
        # полный URL — лог не пишем, чтобы не шуметь в stdio-транспорте.
        return deeplink
    raise _util.ToolError("shortening deeplinks is not implemented in the port "
                          f"(full URL: {deeplink})")


# --- обработчик --------------------------------------------------------------


def generate_deeplink_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``generateDeeplink`` в режиме read-only (``generateDeeplinkReadOnly``)."""
    url = generate_deeplink_with_mode(args, ctx, allow_shorten=False)
    return _util.ok(url, args).to_mcp()


HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    "generateDeeplink": generate_deeplink_handler,
}


def register(registry: ToolRegistry, module_name: str = __name__) -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)


def handlers_for(name: str) -> Any:
    """Точка расширения: обработчик конкретного инструмента (по Go-обработчику)."""
    return HANDLERS.get(name)
