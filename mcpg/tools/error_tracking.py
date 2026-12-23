"""Домен error-tracking: чтение проектов Error Tracking (issue #11).

Порт Go ``tools/errortracking_projects.go`` / ``errortracking.go``: операции
list/get/timeline/list_releases/get_release_status/list_environments/
list_transactions/list_fields/list_field_values.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from ..core.context import ToolContext
from . import _util
from .provisioning import grafana_namespace

DOMAIN_GO = "AddErrorTrackingTools"
MODULE = "error_tracking"
TOOL_COUNT = 8
GO_LOCATIONS = ()
GROUP = "error-tracking.ext.grafana.app"
LIMIT = 100


def _request(ctx: ToolContext, args: dict[str, Any], method: str, path: str,
             query: dict[str, Any] | None = None, body: Any = None) -> Any:
    ns = grafana_namespace(ctx, args)
    from urllib.parse import quote, urlencode

    url = (f"/apis/{GROUP}/v0alpha1/namespaces/{quote(ns, safe='')}/{path}")
    clean = {k: v for k, v in (query or {}).items() if v not in (None, "")}
    resp = _util.grafana_request(
        ctx, method, url, params=clean or None, json_payload=body,
        args=args, what=f"error tracking {path}")
    return _util.json_body(resp)


def _project_id(ctx: ToolContext, args: dict[str, Any], project: str) -> int:
    text = string_or_empty(project)
    if text.isdigit() and int(text) > 0:
        return int(text)
    if not text:
        raise _util.ToolError("project is required")
    data = _request(ctx, args, "GET", "projects", {"name": text})
    projects = (data or {}).get("projects") or []
    if not projects:
        raise _util.ToolError(f"error tracking: no project is named {text!r}")
    return int(projects[0]["id"])


def string_or_empty(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _window(args: dict[str, Any], fallback_hours: int = 0) -> dict[str, str]:
    start = string_or_empty(args.get("start"))
    end = string_or_empty(args.get("end"))
    from_dt = None
    to_dt = None
    if start:
        from_dt = _util.parse_time_param(start, is_end=False)
    if end:
        to_dt = _util.parse_time_param(end, is_end=True)
    if fallback_hours:
        now = datetime.now(timezone.utc)
        to_dt = to_dt or now
        from_dt = from_dt or (to_dt - timedelta(hours=fallback_hours))
    query: dict[str, str] = {}
    if from_dt is not None:
        query["from"] = from_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if to_dt is not None:
        query["to"] = to_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return query


def _lookup(ctx: ToolContext, args: dict[str, Any], path: str, key: str,
            query: dict[str, Any] | None = None) -> dict[str, Any]:
    data = _request(ctx, args, "GET", path, query)
    rows = (data or {}).get(key) if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise _util.ToolError(f"error tracking: decode {key}")
    result = {"truncated": len(rows) >= LIMIT}
    if isinstance(data, dict):
        result.update(data)
    return result


def error_tracking_projects_read_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingProjectsRead``: операции чтения проектов."""
    op = string_or_empty(args.get("operation"))
    if op == "list":
        data = _request(ctx, args, "GET", "projects")
        projects = (data or {}).get("projects") or []
        truncated = len(projects) > LIMIT
        projects = projects[:LIMIT]
        for project in projects:
            project.pop("dsn", None)
        return _util.ok({"projects": projects, "truncated": truncated}, args).to_mcp()
    if op == "list_field_values" and not string_or_empty(args.get("key")):
        raise _util.ToolError("key is required for 'list_field_values'")
    allowed = {"list", "get", "timeline", "get_release_status", "list_releases",
               "list_environments", "list_transactions", "list_fields",
               "list_field_values"}
    if op not in allowed:
        raise _util.ToolError(f"unknown operation {op!r}")
    if op in ("get", "get_release_status", "list_transactions"):
        window = {}
    else:
        window = _window(args, 24 if op == "timeline" else 0)
    project_id = _project_id(ctx, args, string_or_empty(args.get("project")))
    if op == "get":
        data = _request(ctx, args, "GET", f"projects/{project_id}")
        return _util.ok(data, args).to_mcp()
    if op == "timeline":
        if args.get("bucket"):
            window["bucket"] = str(args["bucket"])
        data = _request(ctx, args, "GET", f"projects/{project_id}/timeline", window)
        return _util.ok(data, args).to_mcp()
    if op == "get_release_status":
        limit = min(int(args.get("limit") or 0), 50) or 10
        releases = (_request(ctx, args, "GET", f"projects/{project_id}/releases") or {}).get("releases") or []
        if not releases:
            raise _util.ToolError("the project has no releases yet")
        release = releases[0]
        wanted = string_or_empty(args.get("release"))
        if wanted:
            match = next((r for r in releases if r.get("release") == wanted), None)
            if match is None:
                raise _util.ToolError(
                    f"release {wanted!r} is not among the project's latest 100 releases")
            release = match
        sections = {
            "regressed": {"status": "regressed", "regressedFrom": release.get("firstSeen", ""),
                          "sort": "lastSeen"},
            "new": {"status": "open", "reviewed": "false",
                    "firstSeenFrom": release.get("firstSeen", ""), "sort": "lastSeen"},
            "busiest": {"release": release.get("release", ""),
                        "from": release.get("firstSeen", ""), "sort": "eventsInRange"},
        }
        out: dict[str, Any] = {"release": release}
        for section, query in sections.items():
            query = dict(query, limit=limit + 1)
            page = _request(ctx, args, "GET", f"projects/{project_id}/errors", query) or {}
            errors = page.get("errors") or []
            out["project"] = page.get("project")
            out[section] = {"errors": errors[:limit],
                            "truncated": len(errors) > limit or bool(page.get("nextCursor"))}
        return _util.ok(out, args).to_mcp()
    if op == "list_releases":
        return _util.ok(_lookup(ctx, args, f"projects/{project_id}/releases",
                                "releases", window), args).to_mcp()
    if op == "list_environments":
        return _util.ok(_lookup(ctx, args, f"projects/{project_id}/environments",
                                "environments", window), args).to_mcp()
    if op == "list_transactions":
        return _util.ok(_lookup(ctx, args, f"projects/{project_id}/transactions",
                                "transactions"), args).to_mcp()
    if op == "list_fields":
        return _util.ok(_lookup(ctx, args, f"projects/{project_id}/customFields",
                                "customFields", window), args).to_mcp()
    if op == "list_field_values":
        query = dict(window, key=str(args["key"]))
        if args.get("prefix"):
            query["prefix"] = str(args["prefix"])
        return _util.ok(_lookup(ctx, args, f"projects/{project_id}/customFields/values",
                                "values", query), args).to_mcp()
    raise _util.ToolError(f"unknown operation {op!r}")


def error_tracking_projects_write_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingProjectsWrite``: create/update проекта."""
    op = string_or_empty(args.get("operation"))
    body: dict[str, Any] = {}
    for key, json_key in (("name", "name"), ("description", "description"),
                          ("sourceRepoUrl", "sourceRepoUrl")):
        if args.get(key) is not None:
            body[json_key] = args[key]
    if op == "create":
        if not string_or_empty(args.get("name")):
            raise _util.ToolError("name is required for 'create'")
        data = _request(ctx, args, "POST", "projects", body=body)
        return _util.ok(data, args).to_mcp()
    if op == "update":
        if not body:
            raise _util.ToolError(
                "update needs name, description or sourceRepoUrl")
        project_id = _project_id(ctx, args, string_or_empty(args.get("project")))
        data = _request(ctx, args, "PATCH", f"projects/{project_id}", body=body)
        return _util.ok(data, args).to_mcp()
    raise _util.ToolError(f"unknown operation {op!r}")


def error_tracking_sourcemaps_read_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingSourcemapsRead``: list/status source maps."""
    op = string_or_empty(args.get("operation"))
    if op not in ("list", "status"):
        raise _util.ToolError(f"unknown operation {op!r}, must be one of: list, status")
    release = string_or_empty(args.get("release"))
    if op == "status" and not release:
        raise _util.ToolError("release is required for 'status'")
    project_id = _project_id(ctx, args, string_or_empty(args.get("project")))
    query: dict[str, Any] = {}
    if release:
        query["release"] = release
    if op == "status":
        data = _request(ctx, args, "GET",
                        f"projects/{project_id}/sourcemaps/status", query) or {}
        data["release"] = release
        return _util.ok(data, args).to_mcp()
    if args.get("cursor"):
        query["cursor"] = str(args["cursor"])
    page = _request(ctx, args, "GET", f"projects/{project_id}/sourcemaps", query) or {}
    rows = page.get("sourcemaps") or []
    limit = int(args.get("limit") or 0) or 100
    next_cursor = str(page.get("nextCursor") or "")
    result = {"sourcemaps": rows[:limit],
              "truncated": len(rows) > limit or bool(next_cursor)}
    if next_cursor:
        result["next_cursor"] = next_cursor
    return _util.ok(result, args).to_mcp()


def error_tracking_sourcemaps_write_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingSourcemapsWrite``: delete source maps релиза/файла."""
    op = string_or_empty(args.get("operation"))
    if op != "delete":
        raise _util.ToolError(f"unknown operation {op!r}, must be: delete")
    release = string_or_empty(args.get("release"))
    if not release:
        raise _util.ToolError("release is required for 'delete'")
    project_id = _project_id(ctx, args, string_or_empty(args.get("project")))
    query: dict[str, Any] = {"release": release}
    if args.get("file"):
        query["file"] = str(args["file"])
    data = _request(ctx, args, "DELETE", f"projects/{project_id}/sourcemaps", query)
    return _util.ok(data, args).to_mcp()


def _heatmap_id(ctx: ToolContext, args: dict[str, Any], heatmap: str) -> int:
    text = string_or_empty(heatmap)
    if text.isdigit() and int(text) > 0:
        return int(text)
    if not text:
        raise _util.ToolError("heatmap is required")
    data = _request(ctx, args, "GET", "heatmaps") or {}
    for item in data.get("heatmaps") or []:
        if str(item.get("name") or "").lower() == text.lower():
            return int(item["id"])
    raise _util.ToolError(f"error tracking: no heatmap is named {text!r}")


def error_tracking_heatmaps_read_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingHeatmapsRead``: list/get/data/breakdown."""
    op = string_or_empty(args.get("operation"))
    if op == "list":
        return _util.ok(_request(ctx, args, "GET", "heatmaps"), args).to_mcp()
    query: dict[str, Any] = {}
    route = ""
    if op == "data":
        day = string_or_empty(args.get("day"))
        if day:
            parsed = _util.parse_time_param(day, is_end=False)
            query["day"] = parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        route = "/data"
    elif op == "breakdown":
        query = _window(args)
        if "from" not in query or "to" not in query:
            raise _util.ToolError("start and end are required for 'breakdown'")
        query["value"] = string_or_empty(args.get("value"))
        route = "/data/breakdown"
    elif op != "get":
        raise _util.ToolError(f"unknown operation {op!r}")
    heatmap_id = _heatmap_id(ctx, args, string_or_empty(args.get("heatmap")))
    data = _request(ctx, args, "GET", f"heatmaps/{heatmap_id}{route}", query)
    return _util.ok(data, args).to_mcp()


def error_tracking_heatmaps_write_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingHeatmapsWrite``: create/update/delete."""
    op = string_or_empty(args.get("operation"))
    body: dict[str, Any] = {}
    for key, alt, json_key in (("name", "name", "name"),
                               ("customFieldKey", "custom_field_key", "customFieldKey"),
                               ("windowDays", "window_days", "windowDays")):
        value = args.get(key) if args.get(key) is not None else args.get(alt)
        if value is not None:
            body[json_key] = value
    project_ids = []
    for project in args.get("projects") or []:
        project_ids.append(_project_id(ctx, args, str(project)))
    if project_ids:
        body["projectIds"] = project_ids
    if op == "create":
        data = _request(ctx, args, "POST", "heatmaps", body=body)
        return _util.ok(data, args).to_mcp()
    if op not in ("update", "delete"):
        raise _util.ToolError(f"unknown operation {op!r}")
    heatmap_id = _heatmap_id(ctx, args, string_or_empty(args.get("heatmap")))
    method = "PATCH" if op == "update" else "DELETE"
    data = _request(ctx, args, method, f"heatmaps/{heatmap_id}",
                    body=body if op == "update" else None)
    return _util.ok(data, args).to_mcp()


def _errors_window(args: dict[str, Any], fallback_hours: int = 0) -> dict[str, Any]:
    return _window(args, fallback_hours)


def error_tracking_errors_read_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingErrorsRead``: ошибки, события, активность, пользователи."""
    op = string_or_empty(args.get("operation"))
    allowed = {"list", "summary", "get", "inspect", "timeline", "list_fields",
               "list_activity", "list_assignees", "list_users", "list_events",
               "get_event"}
    if op not in allowed:
        raise _util.ToolError(f"unknown operation {op!r}")
    error_id = int(args.get("error_id") or 0)
    if op == "get_event" and not string_or_empty(args.get("event_id")):
        raise _util.ToolError("event_id is required for 'get_event'")
    if op in {"get", "inspect", "timeline", "list_fields", "list_activity",
              "list_assignees", "list_events", "get_event"} and error_id <= 0 \
            and op != "list_events":
        raise _util.ToolError(f"error_id is required for {op}")
    project = string_or_empty(args.get("project"))
    project_id = _project_id(ctx, args, project) if project else 0
    if op in {"list", "summary", "list_users"} and not project and op != "list" \
            and op != "summary":
        raise _util.ToolError(f"project is required for {op}")

    if op in ("list", "summary"):
        query: dict[str, Any] = {}
        status = string_or_empty(args.get("status"))
        if status and status not in ("new", "all"):
            query["status"] = status
        elif not status:
            query["status"] = "open,regressed"
        if args.get("search"):
            query["search"] = str(args["search"])
        if args.get("release"):
            query["release"] = str(args["release"])
        if args.get("environment"):
            query["environment"] = str(args["environment"])
        for field in args.get("custom_fields") or []:
            query.setdefault("customField", []).append(str(field))
        if op == "summary":
            query.update(_errors_window(args, 24))
            data = _request(ctx, args, "GET", "inbox/summary", query)
            return _util.ok(data, args).to_mcp()
        if project_id:
            query.update(_errors_window(args, 0))
            query.setdefault("limit", min(int(args.get("limit") or 0) or 25, 100))
            if args.get("cursor"):
                query["cursor"] = str(args["cursor"])
            data = _request(ctx, args, "GET", f"projects/{project_id}/errors", query)
            return _util.ok(data, args).to_mcp()
        query.update(_errors_window(args, 24))
        query.setdefault("limit", min(int(args.get("limit") or 0) or 25, 100))
        if args.get("cursor"):
            query["cursor"] = str(args["cursor"])
        data = _request(ctx, args, "GET", "inbox", query)
        return _util.ok(data, args).to_mcp()

    base = f"projects/{project_id}/errors"
    if op == "get":
        return _util.ok(_request(ctx, args, "GET", f"{base}/{error_id}"), args).to_mcp()
    if op == "get_event":
        return _util.ok(
            _request(ctx, args, "GET",
                     f"{base}/{error_id}/events/{string_or_empty(args.get('event_id'))}"),
            args).to_mcp()
    if op == "inspect":
        return _util.ok(_request(ctx, args, "GET", f"{base}/{error_id}"), args).to_mcp()
    if op == "timeline":
        query = _errors_window(args, 24)
        if args.get("bucket"):
            query["bucket"] = str(args["bucket"])
        return _util.ok(_request(ctx, args, "GET", f"{base}/{error_id}/timeline", query),
                        args).to_mcp()
    if op == "list_fields":
        return _util.ok(_request(ctx, args, "GET", f"{base}/{error_id}/customFields"),
                        args).to_mcp()
    if op == "list_activity":
        query = {"limit": min(int(args.get("limit") or 0) or 20, 50)}
        if args.get("cursor"):
            query["cursor"] = str(args["cursor"])
        return _util.ok(_request(ctx, args, "GET", f"{base}/{error_id}/activity", query),
                        args).to_mcp()
    if op == "list_assignees":
        return _util.ok(_request(ctx, args, "GET", f"{base}/{error_id}/assignees"),
                        args).to_mcp()
    if op == "list_users":
        query = {"query": string_or_empty(args.get("search")),
                 "page": int(args.get("page") or 0) or 1,
                 "limit": min(int(args.get("limit") or 0) or 20, 100)}
        return _util.ok(_request(ctx, args, "GET", f"projects/{project_id}/users", query),
                        args).to_mcp()
    if op == "list_events":
        query = {"limit": min(int(args.get("limit") or 0) or 20, 100)}
        if args.get("cursor"):
            query["cursor"] = str(args["cursor"])
        path = f"projects/{project_id}/rawEvents"
        if error_id > 0:
            path = f"{base}/{error_id}/events"
            query.update(_errors_window(args, 0))
        return _util.ok(_request(ctx, args, "GET", path, query), args).to_mcp()
    raise _util.ToolError(f"unknown operation {op!r}")


def _signed_in_uid(ctx: ToolContext, args: dict[str, Any], value: str) -> str:
    if value != "me":
        return value
    data = _util.json_body(_util.grafana_request(
        ctx, "GET", "/api/user", args=args, what="resolve signed-in user"))
    uid = str((data or {}).get("uid") or "")
    if not uid:
        raise _util.ToolError("resolve user_uid me: no uid in /api/user")
    return uid


def error_tracking_errors_write_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``errorTrackingErrorsWrite``: update/assignees/comments."""
    op = string_or_empty(args.get("operation"))
    allowed = {"update", "add_assignee", "delete_assignee", "create_comment",
               "update_comment", "delete_comment"}
    if op not in allowed:
        raise _util.ToolError(f"unknown operation {op!r}")
    error_id = int(args.get("error_id") or 0)
    project_id = _project_id(ctx, args, string_or_empty(args.get("project")))
    base = f"projects/{project_id}/errors"
    if op == "update":
        ids = args.get("error_ids") or []
        if not ids or len(ids) > 100:
            raise _util.ToolError("update needs 1 to 100 error_ids")
        status = string_or_empty(args.get("status"))
        reviewed = args.get("reviewed")
        if (status == "") == (reviewed is None):
            raise _util.ToolError("update needs either status or reviewed")
        if reviewed is not None and not reviewed:
            raise _util.ToolError("a review cannot be undone, so reviewed must be true")
        ignored_until = string_or_empty(args.get("ignored_until"))
        if ignored_until and status != "ignored":
            raise _util.ToolError("ignored_until needs status ignored")
        counts = {"changed": 0, "skipped": 0, "failed": 0}
        results = []
        for raw_id in ids:
            item = {"id": int(raw_id), "result": "skipped"}
            try:
                before = _request(ctx, args, "GET", f"{base}/{int(raw_id)}") or {}
                from_status = str(before.get("status") or "")
                after = before
                if reviewed is not None and not before.get("reviewed"):
                    after = _request(ctx, args, "POST", f"{base}/{int(raw_id)}/review") or before
                    item["result"] = "changed"
                if status and (status != from_status or ignored_until):
                    body = {"status": status}
                    if ignored_until:
                        body["ignoredUntilAt"] = ignored_until
                    after = _request(ctx, args, "PATCH", f"{base}/{int(raw_id)}",
                                     body=body) or after
                    item["result"] = "changed"
                item["from"] = from_status
                item["to"] = str(after.get("status") or "")
            except _util.ToolError as exc:
                item["result"] = "failed"
                item["error"] = str(exc)
            counts[item["result"]] += 1
            results.append(item)
        return _util.ok({"changed": counts["changed"], "skipped": counts["skipped"],
                         "failed": counts["failed"], "results": results}, args).to_mcp()
    if error_id <= 0:
        raise _util.ToolError(f"error_id is required for {op}")
    path = f"{base}/{error_id}"
    if op in ("add_assignee", "delete_assignee"):
        uid = _signed_in_uid(ctx, args, string_or_empty(args.get("user_uid")))
        if not uid:
            raise _util.ToolError(f"user_uid is required for {op}")
        if op == "add_assignee":
            data = _request(ctx, args, "PUT", f"{path}/assignees/{uid}")
            return _util.ok(data, args).to_mcp()
        _request(ctx, args, "DELETE", f"{path}/assignees/{uid}")
        return _util.ok({"status": "unassigned", "error_id": error_id,
                         "user_uid": uid}, args).to_mcp()
    if op == "create_comment":
        body = string_or_empty(args.get("body"))
        if not body:
            raise _util.ToolError("body is required for create_comment")
        return _util.ok(_request(ctx, args, "POST", f"{path}/comments",
                                 body={"body": body}), args).to_mcp()
    comment_id = int(args.get("comment_id") or 0)
    if comment_id <= 0:
        raise _util.ToolError(f"comment_id is required for {op}")
    if op == "update_comment":
        body = string_or_empty(args.get("body"))
        if not body:
            raise _util.ToolError("body is required for update_comment")
        return _util.ok(_request(ctx, args, "PATCH", f"{path}/comments/{comment_id}",
                                 body={"body": body}), args).to_mcp()
    return _util.ok(_request(ctx, args, "DELETE", f"{path}/comments/{comment_id}"),
                    args).to_mcp()


HANDLERS = {
    "errorTrackingProjectsRead": error_tracking_projects_read_handler,
    "errorTrackingProjectsWrite": error_tracking_projects_write_handler,
    "errorTrackingSourcemapsRead": error_tracking_sourcemaps_read_handler,
    "errorTrackingSourcemapsWrite": error_tracking_sourcemaps_write_handler,
    "errorTrackingHeatmapsRead": error_tracking_heatmaps_read_handler,
    "errorTrackingHeatmapsWrite": error_tracking_heatmaps_write_handler,
    "errorTrackingErrorsRead": error_tracking_errors_read_handler,
    "errorTrackingErrorsWrite": error_tracking_errors_write_handler,
}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
