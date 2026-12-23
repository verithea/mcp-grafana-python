"""Домен SDD ``provisioning`` (2 инструмента) — порт Go ``tools/provisioning.go``.

Карта Go-источников (тег ``v2.0.2``):
    * ``tools/provisioning.go`` — ``listProvisioningRepositories`` и
      ``validateProvisioningFile`` (валидация файла dry-run через app-platform
      API ``/apis/provisioning.grafana.app/v0alpha1``);
    * ``mcpgrafana.go`` — ``GrafanaNamespace``: namespace берётся из
      ``/api/frontend/settings`` (поле ``namespace``); если поля нет (Grafana до
      v10.2.3) — ``default`` для org ≤ 1, иначе ``org-<id>``.

Защитные проверки ``repo``/``path`` перенесены дословно (порт ``validateRepoSlug``
и ``validateRepoPath``): без разделителей пути в ``repo``, без ``.``/``..``.
"""
from __future__ import annotations

from typing import Any, Callable
from urllib.parse import quote

from ..core.context import ToolContext
from ..core.errors import McpgError
from . import _util
from ._util import ToolError

MODULE = "provisioning"

API_PREFIX = "/apis/provisioning.grafana.app/v0alpha1/namespaces"


# --- namespace (порт GrafanaNamespace / orgNamespace) ------------------------


def org_namespace(org_id: int) -> str:
    """Порт ``orgNamespace``: org ≤ 1 → ``default``, иначе ``org-<id>``."""
    return "default" if org_id <= 1 else f"org-{org_id}"


def grafana_namespace(ctx: ToolContext, args: dict[str, Any] | None = None) -> str:
    """Namespace app-platform API: из ``/api/frontend/settings.namespace`` или из org."""
    org = _util.org_of(ctx, args or {})
    try:
        resp = _util.grafana_request(ctx, "GET", "/api/frontend/settings", args=args,
                                     what="resolve grafana namespace")
        data = _util.json_body(resp)
    except McpgError as exc:
        raise ToolError(
            f"resolve grafana namespace from /api/frontend/settings: {exc}") from exc
    if isinstance(data, dict) and data.get("namespace"):
        return str(data["namespace"])
    return org_namespace(org)


# --- защитные проверки (порт validateRepoSlug / validateRepoPath) ------------


def validate_repo_slug(field_name: str, value: str) -> None:
    """Порт ``validateRepoSlug``: обязателен, без ``/`` и ``\\``, не ``.``/``..``."""
    if not value:
        raise ToolError(f"{field_name} is required")
    if "/" in value or "\\" in value:
        raise ToolError(f"{field_name} must not contain path separators")
    if value in (".", ".."):
        raise ToolError(f"{field_name} must not be a relative-directory reference")


def validate_repo_path(field_name: str, value: str) -> None:
    """Порт ``validateRepoPath``: без ``.``/``..`` сегментов, не только из слэшей."""
    if not value:
        raise ToolError(f"{field_name} is required")
    normalized = value.replace("\\", "/")
    if not normalized.strip("/"):
        raise ToolError(f"{field_name} must reference a file")
    for segment in normalized.split("/"):
        if segment in (".", ".."):
            raise ToolError(f"{field_name} must not contain relative-directory segments")


# --- обработчики -------------------------------------------------------------


def list_provisioning_repositories_handler(args: dict[str, Any],
                                           ctx: ToolContext) -> dict[str, Any]:
    """``list_provisioning_repositories``: репозитории git-sync → slim-сводка."""
    ns = grafana_namespace(ctx, args)
    validate_repo_slug("namespace", ns)
    resp = _util.grafana_request(
        ctx, "GET", f"{API_PREFIX}/{quote(ns, safe='')}/repositories", args=args,
        what="list repositories", accept_status=(200,))
    if resp.status != 200:
        raise ToolError(f"list repositories: HTTP {resp.status} - {resp.text()[:1024]}")
    data = _util.json_body(resp)
    if not isinstance(data, dict):
        raise ToolError("decode response: ожидался JSON-объект")
    out: list[dict[str, Any]] = []
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        metadata = item.get("metadata") or {}
        spec = item.get("spec") or {}
        status = item.get("status") or {}
        rtype = str(spec.get("type") or "")
        row: dict[str, Any] = {
            "name": metadata.get("name"),
            "type": rtype,
            "syncEnabled": bool((spec.get("sync") or {}).get("enabled")),
            "healthy": bool(((status.get("health") or {}).get("healthy"))),
        }
        if spec.get("title"):
            row["title"] = spec["title"]
        if spec.get("workflows"):
            row["workflows"] = list(spec["workflows"])
        if (status.get("sync") or {}).get("state"):
            row["syncState"] = status["sync"]["state"]
        if rtype == "github":
            gh = spec.get("github") or {}
            src = gh
        elif rtype == "git":
            src = spec.get("git") or {}
        elif rtype == "local":
            src = None
            if (spec.get("local") or {}).get("path"):
                row["path"] = spec["local"]["path"]
        else:
            src = None
        if src:
            for key in ("url", "branch", "path"):
                if src.get(key):
                    row[key] = src[key]
        out.append(row)
    return _util.ok(out, args).to_mcp()


def validate_provisioning_file_handler(args: dict[str, Any],
                                       ctx: ToolContext) -> dict[str, Any]:
    """``validate_provisioning_file``: dry-run apply файла репозитория."""
    repo = str(args.get("repo") or "")
    path = str(args.get("path") or "")
    validate_repo_slug("repo", repo)
    validate_repo_path("path", path)
    ns = grafana_namespace(ctx, args)
    validate_repo_slug("namespace", ns)

    escaped_path = quote(path.lstrip("/"), safe="/")
    url = (f"{API_PREFIX}/{quote(ns, safe='')}/repositories/{quote(repo, safe='')}"
           f"/files/{escaped_path}")
    params = {"ref": args["ref"]} if args.get("ref") else None
    # 4xx — штатный ответ валидатора (``Status`` с ``details.causes``), а не сбой
    # транспорта: передаём как есть, чтобы разобрать причины ниже (как в Go, где
    # тело разбирается явно при 400..499).
    resp = _util.grafana_request(ctx, "GET", url, params=params, args=args,
                                 what="validate file", accept_status=(200, 206, 400, 401, 403,
                                                                     404, 405, 409, 422))

    if resp.status in (200, 206):
        raw = _util.json_body(resp)
        if not isinstance(raw, dict):
            raise ToolError("decode response: ожидался JSON-объект")
        errors = raw.get("errors") or []
        resource = raw.get("resource") or {}
        out: dict[str, Any] = {
            "valid": len(errors) == 0,
        }
        if resource.get("action"):
            out["action"] = resource["action"]
        rtype = resource.get("type") or {}
        if isinstance(rtype, dict) and rtype:
            out["type"] = {k: rtype[k] for k in ("group", "kind", "resource", "version")
                           if rtype.get(k)}
        if errors:
            out["errors"] = [{"message": str(m)} for m in errors]
        return _util.ok(out, args).to_mcp()

    body = resp.text()
    # «Тело не JSON» — не причина падать: разбор ошибки ниже честно отдаёт
    # ``validate file: HTTP <код> - <тело>`` (требование теста S-4h).
    try:
        status = _util.json_body(resp)
    except McpgError:
        status = None
    if (400 <= resp.status < 500 and isinstance(status, dict)
            and status.get("kind") == "Status"):
        details = status.get("details") or {}
        causes = details.get("causes") or []
        out = {"valid": False}
        errs: list[dict[str, Any]] = []
        if causes:
            for cause in causes:
                if not isinstance(cause, dict):
                    continue
                row: dict[str, Any] = {"message": cause.get("message") or ""}
                if cause.get("field"):
                    row["field"] = cause["field"]
                if cause.get("reason"):
                    row["reason"] = cause["reason"]
                errs.append(row)
        else:
            row = {"message": status.get("message") or ""}
            if status.get("reason"):
                row["reason"] = status["reason"]
            errs.append(row)
        out["errors"] = errs
        return _util.ok(out, args).to_mcp()

    raise ToolError(f"validate file: HTTP {resp.status} - {body[:1024]}")


#: ключи привязки — имена Go-обработчиков из контрактов SDD
HANDLERS: dict[str, Callable[[dict[str, Any], ToolContext], dict[str, Any]]] = {
    "listProvisioningRepositories": list_provisioning_repositories_handler,
    "validateProvisioningFile": validate_provisioning_file_handler,
}


def register(registry: Any, module_name: str = "") -> None:
    """Зарегистрировать инструменты домена (реализации — по Go-обработчику)."""
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
