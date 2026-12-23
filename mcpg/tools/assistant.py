"""Домен assistant: ask_assistant через A2A JSON-RPC/SSE."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from ..core.context import ToolContext
from . import _util

DOMAIN_GO = "AddAssistantTools"
MODULE = "assistant"
TOOL_COUNT = 1
GO_LOCATIONS = ()
AGENT_ID = "grafana_assistant_api"
PATH = f"/api/plugins/grafana-assistant-app/resources/api/v1/a2a/agents/{AGENT_ID}"
TERMINAL = {"completed", "failed", "canceled", "timeout"}


def _time_context() -> str:
    now = datetime.now().astimezone()
    return ("<context><time_iso_utc>"
            + now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            + "</time_iso_utc><time_iso_local>"
            + now.strftime("%Y-%m-%dT%H:%M:%S%z")
            + "</time_iso_local><timezone>"
            + (now.tzname() or "local")
            + "</timezone></context>")


def _request(prompt: str, context_id: str) -> dict[str, Any]:
    message = {"kind": "message", "role": "user",
               "parts": [{"kind": "text", "text": prompt}],
               "messageId": str(uuid.uuid4())}
    params = {"message": message}
    if context_id:
        params["contextId"] = context_id
    return {"jsonrpc": "2.0", "id": str(uuid.uuid4()),
            "method": "message/stream", "params": params}


def _ids(result: dict[str, Any], task_id: Any, context_id: Any) -> None:
    if not result.get("contextId") and context_id:
        result["contextId"] = str(context_id)


def _parse_event(data: str, result: dict[str, Any], texts: list[str]) -> bool:
    try:
        payload = json.loads(data)
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    if payload.get("error"):
        err = payload["error"]
        raise _util.ToolError(
            f"received an error from Grafana Assistant ({err.get('code')}): "
            f"{err.get('message')}")
    body = payload.get("result")
    if not isinstance(body, dict):
        return False
    kind = body.get("kind")
    if kind == "status-update":
        _ids(result, body.get("taskId"), body.get("contextId"))
        state = str(((body.get("status") or {}).get("state")) or "")
        if state in TERMINAL:
            if state != "completed":
                raise _util.ToolError(f"the Grafana Assistant task {state}")
            return True
    elif kind == "artifact-update":
        _ids(result, body.get("taskId"), body.get("contextId"))
        artifact = body.get("artifact") or {}
        if artifact.get("name") == "step.message":
            for part in artifact.get("parts") or []:
                if part.get("kind") == "text" and part.get("text"):
                    texts.append(str(part["text"]))
    elif kind == "task":
        _ids(result, body.get("id"), body.get("contextId"))
        if not texts:
            for artifact in body.get("artifacts") or []:
                if artifact.get("name") != "step.message":
                    continue
                for part in artifact.get("parts") or []:
                    if part.get("kind") == "text" and part.get("text"):
                        texts.append(str(part["text"]))
        state = str(((body.get("status") or {}).get("state")) or "")
        if state in TERMINAL:
            if state != "completed":
                raise _util.ToolError(f"the Grafana Assistant task {state}")
            return True
    return False


def ask_assistant_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``askAssistant``: POST message/stream и разбор SSE до терминального состояния."""
    prompt = str(args.get("prompt") or "")
    if not prompt.strip():
        raise _util.ToolError("prompt is required and must not be empty")
    body = _request(prompt + "\n" + _time_context(),
                    str(args.get("contextId") or "").strip())
    resp = _util.grafana_request(
        ctx, "POST", PATH, json_payload=body, args=args, what="Grafana Assistant",
        extra_headers={"Accept": "text/event-stream", "X-App-Source": "mcp-grafana"})
    if resp.status != 200:
        detail = resp.body.decode("utf-8", "replace")[:1024]
        raise _util.ToolError(
            f"Grafana Assistant returned status {resp.status}: {detail}".strip())
    result: dict[str, Any] = {}
    texts: list[str] = []
    terminal = False
    for line in resp.body.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        data = line[len("data:"):].strip()
        if not data:
            continue
        if _parse_event(data, result, texts):
            terminal = True
            break
    result["response"] = "\n".join(texts)
    if not terminal:
        raise _util.ToolError(
            "the Grafana Assistant stream ended before the task completed"
            + ("; partial response: " + result["response"] if result["response"] else ""))
    if not result.get("contextId"):
        result.pop("contextId", None)
    return _util.ok(result, args).to_mcp()


HANDLERS = {"askAssistant": ask_assistant_handler}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
