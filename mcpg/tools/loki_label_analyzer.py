"""Домен loki_label_analyzer: analyze_loki_labels (issue #11)."""
from __future__ import annotations

from typing import Any

from ..core.context import ToolContext
from . import _util
from .loki import loki_backend_for_datasource

DOMAIN_GO = "AddLokiLabelAnalyzerTools"
MODULE = "loki_label_analyzer"
TOOL_COUNT = 1
GO_LOCATIONS = ()
BASE_LABELS = ("app", "service", "env", "cluster", "region", "level",
               "job", "team", "source", "classification")
ALWAYS_REMOVE = {
    "user_id": "Unbounded per-user identifier — move to structured metadata.",
    "request_id": "Unbounded per-request identifier — move to structured metadata.",
    "trace_id": "Unbounded per-trace identifier — keep in structured metadata only.",
    "span_id": "Unbounded per-span identifier — keep in structured metadata only.",
    "session_id": "Unbounded per-session identifier — move to structured metadata.",
    "transaction": "Looks like a per-transaction identifier — move to structured metadata.",
    "uuid": "UUID-shaped value — move to structured metadata.",
}
PREFER_METADATA = {
    "pod": "Transient in Kubernetes — typical 5x stream reduction when removed.",
    "node": "Transient and rarely used in selectors — move to structured metadata.",
    "container_id": "Transient identifier — move to structured metadata.",
    "instance": "Often high cardinality; evaluate whether queries actually filter on it.",
    "version": "Churns on every release — move to structured metadata.",
    "image": "Churns on every release — move to structured metadata.",
    "tag": "Churns on every release — move to structured metadata.",
    "process_id": "Transient identifier — move to structured metadata.",
    "filename": "Highly variable in Kubernetes — normalise or move out of labels.",
}
GOOD = {"app", "service", "env", "environment", "cluster", "region", "level",
        "job", "team", "squad", "source", "classification", "namespace",
        "workload", "container", "platform"}


def _band(count: int) -> str:
    if count < 0:
        return "unknown"
    if count < 10:
        return "low"
    if count < 100:
        return "medium"
    if count < 1000:
        return "high"
    if count < 10000:
        return "very_high"
    return "extreme"


def _verdict(label: dict[str, Any]) -> dict[str, Any]:
    name = str(label.get("name") or "").strip()
    count = int(label.get("uniqueValues") or -1)
    band = _band(count)
    verdict, reason = "keep", "Low-cardinality label useful in selectors."
    if label.get("unbounded"):
        verdict, reason = "remove", "Unbounded value set — move to structured metadata."
    elif name in ALWAYS_REMOVE:
        verdict, reason = "remove", ALWAYS_REMOVE[name]
    elif name in PREFER_METADATA:
        verdict, reason = "move_to_metadata", PREFER_METADATA[name]
    elif name in GOOD:
        verdict, reason = "keep", "Canonical low-cardinality label."
    elif band in ("very_high", "extreme"):
        verdict, reason = "remove", "Cardinality above 1000 unique values."
    elif band == "high" and str(label.get("usedInQueries") or "") != "always":
        verdict, reason = "remove", "High cardinality and not always used in queries."
    return {"label": name, "verdict": verdict, "reason": reason,
            "uniqueValues": count, "band": band,
            "usedInQueries": label.get("usedInQueries") or "",
            "sampleValues": list(label.get("sampleValues") or [])[:10]}


def _live_labels(ctx: ToolContext, args: dict[str, Any], uid: str,
                 start: str, end: str, max_labels: int) -> list[dict[str, Any]]:
    backend = loki_backend_for_datasource(ctx, uid, args)
    names = backend.json("/labels", {"start": start, "end": end}) or []
    if isinstance(names, dict):
        names = names.get("data") or []
    out = []
    for name in list(names)[:max_labels]:
        values = backend.json(f"/label/{name}/values", {"start": start, "end": end}) or []
        if isinstance(values, dict):
            values = values.get("data") or []
        out.append({"name": str(name), "uniqueValues": len(values),
                    "sampleValues": [str(v) for v in list(values)[:10]]})
    return out


def analyze_loki_labels_handler(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """``analyzeLokiLabels``: статический аудит + live cardinality."""
    labels = [l for l in (args.get("labels") or []) if isinstance(l, dict)]
    uid = str(args.get("datasourceUid") or "").strip()
    if not uid and not labels:
        raise _util.ToolError("either datasourceUid or labels must be supplied")
    start = str(args.get("startRfc3339") or "now-1h")
    end = str(args.get("endRfc3339") or "now")
    if uid and not labels:
        labels = _live_labels(ctx, args, uid, start, end,
                              int(args.get("maxLabels") or 50) or 50)
    audits = [_verdict(label) for label in labels]
    present = {a["label"] for a in audits}
    expected = list(args.get("expectedBaseLabels") or BASE_LABELS)
    missing = [name for name in expected if name not in present]
    recommended = sorted({a["label"] for a in audits if a["verdict"] == "keep"} | set(expected))
    audit = {"labels": audits, "missingBaseLabels": missing,
             "recommendedLabels": recommended}
    result: dict[str, Any] = {"audit": audit}
    if args.get("perfMetrics"):
        metrics = args["perfMetrics"] or {}
        result["queryPerformance"] = {
            "verdict": "ok" if float(metrics.get("executionTimeSec") or 0) < 10
            else "slow",
            "executionTimeSec": float(metrics.get("executionTimeSec") or 0),
            "totalLines": int(metrics.get("totalLines") or 0),
        }
    return _util.ok(result, args).to_mcp()


HANDLERS = {"analyzeLokiLabels": analyze_loki_labels_handler}


def register(registry, module_name: str = __name__) -> None:
    _util.register_impls(registry, MODULE, HANDLERS, module_name or __name__)
