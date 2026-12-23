"""Org-id — порт ``orgid.go``.

Две модели, как в Go-версии:
    * статическая — ``GRAFANA_ORG_ID`` задаёт org на весь сервер (заголовок
      ``X-Grafana-Org-Id`` для клиента);
    * динамическая (``--dynamic-multi-org``) — на каждом вызове инструмента
      допускается необязательный аргумент ``orgId``, который перекрывает
      статический org для этого вызова.

Здесь — только вычисление целевого org и инъекция поля ``orgId`` в схему
инструмента (сети нет).
"""
from __future__ import annotations

from typing import Any

from .config import Config
from .errors import SchemaError

ORG_ID_ARGUMENT = "orgId"
ORG_ID_DESCRIPTION = (
    "Grafana org ID to target for this call, overriding the connection's default org."
)


def resolve_org_id(cfg: Config, args: dict[str, Any]) -> int:
    """Целевой org для вызова: аргумент ``orgId`` (если разрешён) > статический org.

    При включённой динамической модели аргумент обязан быть целым >= 0.
    """
    if cfg.dynamic_multi_org:
        raw = args.get(ORG_ID_ARGUMENT)
        if raw is not None and raw != "":
            try:
                val = int(raw)
            except (TypeError, ValueError) as exc:
                raise SchemaError(
                    f"аргумент {ORG_ID_ARGUMENT} должен быть целым: {raw!r}"
                ) from exc
            if val < 0:
                raise SchemaError(f"аргумент {ORG_ID_ARGUMENT} должен быть >= 0: {val}")
            return val
    return cfg.org_id


def inject_org_id_property(schema: dict[str, Any]) -> dict[str, Any]:
    """Добавить ``orgId`` в схему инструмента (копия; исходная схема не мутируется)."""
    out = dict(schema)
    props = dict(out.get("properties") or {})
    if ORG_ID_ARGUMENT not in props:
        props[ORG_ID_ARGUMENT] = {"type": "integer", "description": ORG_ID_DESCRIPTION}
    out["properties"] = props
    return out


def org_header(cfg: Config, org_id: int) -> dict[str, str]:
    """Заголовок org для исходящего запроса (пустой, если org не задан)."""
    if org_id:
        return {"X-Grafana-Org-Id": str(org_id)}
    return {}
