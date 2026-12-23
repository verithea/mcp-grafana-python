"""Загрузчик машиночитаемых контрактов SDD (без сети, только чтение файлов).

Контракт = одна запись ``contracts_schema.json`` + соответствующая строка
``tools_registry.csv`` (если она есть). Поля ``files`` (файлы Go, где живёт
обработчик) вычисляются по ``layers_map.csv`` — из этого выводятся модули доменов.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
PRODUCT_DIR = os.path.dirname(_HERE)  # каталог продукта
# «Живой» источник контрактов вне репозитория можно указать явно переменной
# окружения MCPG_SPEC_SOURCE_DIR; по умолчанию читается снимок контрактов
# в mcpg_spec/snapshot/.
SOURCE_DIR = os.environ.get("MCPG_SPEC_SOURCE_DIR", "")
SNAPSHOT_DIR = os.path.join(_HERE, "snapshot")

REL_SCHEMA = "contracts_schema.json"
REL_REGISTRY = "tools_registry.csv"
REL_LAYERS = "layers_map.csv"


class SpecError(RuntimeError):
    """Контракты SDD отсутствуют, повреждены или противоречивы."""


@dataclass
class Contract:
    """Один MCP-инструмент по SDD."""

    name: str
    input_schema: dict[str, Any]
    access: str = ""  # read | write
    title: str = ""
    description_source: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)
    registry: dict[str, str] = field(default_factory=dict)
    go_files: list[str] = field(default_factory=list)
    # слой публичного описания (Э-3, из оракула): текст для модели, аннотации, _meta
    description: str = ""
    annotations: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    empty_schema_expected: bool = False
    profile_variants: dict[str, Any] = field(default_factory=dict)

    # --- производные признаки -------------------------------------------------
    @property
    def domain_fn(self) -> str:
        """Имя Go-функции регистратора (``AddPrometheusTools``) либо пустая строка.

        Для инструментов апстрима без строки в ``tools_registry.csv`` домен
        приходит из провенанса контракта (``provenance.domain_fn``).
        """
        return (self.registry.get("domain_fn")
                or self.provenance.get("domain_fn") or "").strip()

    @property
    def go_handler(self) -> str:
        """Имя Go-обработчика инструмента (``queryPrometheusForApp``) либо пустая строка.

        Уникально в пределах домена; используется рабочим слоем (В1-6) как ключ
        привязки реализации к контракту SDD — без литералов имён инструментов в коде.

        Источник (Э-3, порядок приоритета): реестр (колонка ``handler``, если есть) →
        провенанс контракта (``handler`` из Go-объявления, заполняет ``contract_gen``) →
        **обратный индекс** реестра (Go-обработчик → инструмент из инвентаризации).
        """
        direct = (self.registry.get("handler") or self.provenance.get("handler") or "").strip()
        if direct:
            return direct
        return _HANDLER_INDEX().get(self.name, "").strip()

    @property
    def go_file(self) -> str:
        return (self.registry.get("file") or self.provenance.get("go_file") or "").strip()

    @property
    def line(self) -> str:
        return str(self.registry.get("line") or self.provenance.get("go_line") or "").strip()

    @property
    def domain(self) -> str:
        """Домен инструмента в терминах Go-регистратора (или ``unassigned``).

        ``domain_map.csv`` содержит имена вида ``AddPrometheusTools``; значение
        ``(нет)`` означает «инструмент не входит в состав ни одного домена».
        """
        d = self.domain_fn
        if not d or d.startswith("("):
            return "unassigned"
        return d

    @property
    def module(self) -> str:
        """Имя python-модуля домена: ``AddPrometheusTools`` -> ``prometheus``.

        Если в домене один файл Go — имя модуля берётся из файла
        (``tools/prom_backend.go`` -> ``prom_backend``), иначе из имени домена.
        """
        base = self.domain
        if base == "unassigned":
            return "unassigned"
        stem = base[3:] if base.startswith("Add") else base
        stem = stem[:-5] if stem.endswith("Tools") else stem
        if not stem:
            return "unassigned"
        return _snake(stem)

    @property
    def properties(self) -> dict[str, Any]:
        return self.input_schema.get("properties") or {}

    @property
    def required(self) -> list[str]:
        return list(self.input_schema.get("required") or [])

    @property
    def is_stub(self) -> bool:
        """Обработчик ещё не реализован (заглушка генератора)."""
        return not self.registry.get("handler_status") or self.registry.get(
            "handler_status"
        ) == "stub"

    def to_public(self) -> dict[str, Any]:
        """Публичное описание инструмента для MCP ``tools/list`` (формат Go-оракула).

        ``name`` / ``description`` / ``inputSchema`` совпадают с `tools/list` Go;
        ``annotations`` и ``_meta`` добавляются, если они есть у контракта (Э-3).
        """
        desc = self.description or self.registry.get("description") or self.description_source or ""
        out: dict[str, Any] = {
            "name": self.name,
            "description": desc,
            "inputSchema": self.input_schema,
        }
        if self.annotations:
            out["annotations"] = dict(self.annotations)
        if self.meta:
            out["_meta"] = dict(self.meta)
        return out


def _snake(name: str) -> str:
    out: list[str] = []
    prev_low = False
    for ch in name:
        if ch.isupper() and prev_low:
            out.append("_")
        out.append(ch.lower())
        prev_low = ch.islower() or ch.isdigit()
    s = "".join(out)
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_")


def _md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_csv_dicts(path: str) -> dict[str, dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return {row["tool"]: row for row in csv.DictReader(f, delimiter=";")}


def _read_layers(path: str) -> dict[str, list[str]]:
    """Домен Go -> список prod-файлов (заполняется из layers_map.csv)."""
    out: dict[str, list[str]] = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter=";"):
            dom = (row.get("domain") or "").strip()
            if not dom:
                continue
            out.setdefault(dom, []).append(row["path"])
    return out


def _resolve_source(source: str) -> tuple[str, str, str, str]:
    """Вернуть (schema, registry, layers, метка источника)."""
    if source in ("auto", "spec"):
        snap = (
            os.path.join(SNAPSHOT_DIR, REL_SCHEMA),
            os.path.join(SNAPSHOT_DIR, REL_REGISTRY),
            os.path.join(SNAPSHOT_DIR, REL_LAYERS),
        )
        if os.path.exists(snap[0]) and os.path.exists(snap[1]):
            return snap[0], snap[1], snap[2], "snapshot"
    live = (
        os.path.join(SOURCE_DIR, REL_SCHEMA),
        os.path.join(SOURCE_DIR, REL_REGISTRY),
        os.path.join(SOURCE_DIR, REL_LAYERS),
    )
    if SOURCE_DIR and os.path.exists(live[0]) and os.path.exists(live[1]):
        return live[0], live[1], live[2], "live"
    raise SpecError(
        "контракты SDD не найдены: нет снимка snapshot/ "
        f"({os.path.join(SNAPSHOT_DIR, REL_SCHEMA)}); задайте MCPG_SPEC_SOURCE_DIR"
    )


_CACHE: dict[str, list[Contract]] = {}
_HANDLER_MAP: dict[str, dict[str, str]] = {}


def _HANDLER_INDEX() -> dict[str, str]:
    """Обратный индекс ``tool → Go-обработчик``: колонки ``handler``+``tool`` реестра.

    Реестр инвентаризации заполняет ``handler`` для каждого инструмента; контракт
    в снапшоте наследует это значение в провенанс при генерации (``contract_gen``).
    """
    if "index" not in _HANDLER_MAP:
        _HANDLER_MAP["index"] = {}
    return _HANDLER_MAP["index"]


#: Профили запуска (З-3, K3-1). ``plain`` — без ``--dynamic-multi-org`` и без
#: ``--disable-write``; ``dmo`` — ``--dynamic-multi-org`` (дефолт измерения, итоговая
#: схема контрактов); ``ro`` — ``--disable-write`` (99 инструментов, без write и
#: ``query_sql``). Состав профилей — только из снимков оракула, не из списков в коде.
PROFILES = ("plain", "dmo", "ro", "default", "default-ro")
DEFAULT_PROFILE = "dmo"
_PROFILE_NAMES: dict[str, set[str]] = {}


_VARIANT_REQUIRED = ("description", "title", "access", "annotations", "inputSchema")


def _validate_variant(name: str, profile: str, entry: dict[str, Any]) -> None:
    """Проверить объявление варианта профиля перед применением (тест S-4i, З-3б).

    Вариант — полное объявление оракула для профиля; «полупустой» вариант (нет
    `description`, аннотации не объект или без `readOnlyHint`) молча подменял бы
    контракт. Контракт обязан сам себя описывать: `SpecError` с именем и профилем.
    """
    where = f"вариант профиля {profile!r} инструмента {name!r}"
    if not entry:
        raise SpecError(f"{where} пуст")
    missing = [k for k in _VARIANT_REQUIRED if entry.get(k) in (None, "")]
    if not isinstance(entry.get("annotations"), dict):
        missing.append("annotations: не объект")
    elif "readOnlyHint" not in entry["annotations"]:
        missing.append("annotations.readOnlyHint")
    if not isinstance(entry.get("inputSchema"), dict):
        missing.append("inputSchema: не объект")
    if entry.get("access") not in ("read", "write"):
        missing.append("access: не read|write")
    if missing:
        raise SpecError(f"{where} неполон/испорчен: {', '.join(missing)}")


def _profile_contract(c: Contract, profile: str) -> Contract:
    """Контракт в терминах профиля запуска (копия; кэш держит канонический dmo).

    Если для профиля заведён вариант (`profileVariants`), из него берётся не только
    `inputSchema`, но и объявление инструмента целиком — `description`,
    `description_source`, `title`, `access`, `annotations` (З-3а, K3-1): у
    `--disable-write` Go-регистратор объявляет read-вариант с другим текстом, другим
    `operation.enum` и другими hints. Иначе — из схемы убирается `orgId`.

    Содержимое варианта проверяется (`_validate_variant`, тест S-4i): испорченный
    вариант — `SpecError`, а не молчаливое применение (З-3б).
    """
    if profile == DEFAULT_PROFILE:
        return c
    variants = c.profile_variants or {}
    schema = None
    entry = variants.get(profile)
    if isinstance(entry, dict):
        _validate_variant(c.name, profile, entry)
        schema = entry.get("inputSchema")
    if schema is None:
        # orgId появляется ровно при --dynamic-multi-org (115/119 в dmo, 0/119 в plain)
        schema = json.loads(json.dumps(c.input_schema or {}))
        props = dict(schema.get("properties") or {})
        if "orgId" in props:
            props.pop("orgId")
            schema["properties"] = props
            if "required" in schema:
                schema["required"] = [r for r in schema.get("required") or []
                                      if r != "orgId"]
        return Contract(
            name=c.name, input_schema=schema, access=c.access, title=c.title,
            description_source=c.description_source, provenance=dict(c.provenance),
            registry=dict(c.registry), go_files=list(c.go_files),
            description=c.description, annotations=dict(c.annotations), meta=dict(c.meta),
            empty_schema_expected=c.empty_schema_expected,
            profile_variants=dict(c.profile_variants),
        )
    variant_schema = json.loads(json.dumps(schema))
    ann = dict(entry.get("annotations") or {})
    return Contract(
        name=c.name, input_schema=variant_schema,
        access=entry.get("access") or c.access,
        title=entry.get("title") or c.title,
        description_source=entry.get("description_source") or c.description_source,
        provenance=dict(c.provenance), registry=dict(c.registry),
        go_files=list(c.go_files),
        description=entry.get("description") or c.description,
        annotations=ann, meta=dict(c.meta),
        empty_schema_expected=c.empty_schema_expected,
        profile_variants=dict(c.profile_variants),
    )


def _profile_names(profile: str) -> set[str]:
    """Имена инструментов профиля — из снимка оракула профиля."""
    if profile not in _PROFILE_NAMES:
        path = os.path.join(SNAPSHOT_DIR, "oracle", f"tools_oracle_{profile}.json")
        if not os.path.exists(path):
            raise SpecError(f"нет снимка оракула для профиля {profile!r}: {path}")
        with open(path, encoding="utf-8") as f:
            _PROFILE_NAMES[profile] = {t.get("name") for t in json.load(f) if t.get("name")}
    return _PROFILE_NAMES[profile]


def load_contracts(source: str = "auto", profile: str = DEFAULT_PROFILE) -> list[Contract]:
    """Прочитать контракты из SDD с учётом профиля запуска (З-3, K3-1).

    ``profile`` ∈ ``PROFILES``; неизвестный — ``SpecError`` (молчаливый откат на dmo
    запрещён: измерение стало бы фиктивным). Кэш канонических контрактов — по метке
    источника; профиль применяется копией, кэш не мутируется.
    """
    if profile not in PROFILES:
        raise SpecError(f"неизвестный профиль {profile!r}; допустимы: {', '.join(PROFILES)}")
    contracts = _load_canonical(source)
    if profile == DEFAULT_PROFILE:
        return list(contracts)
    allowed = _profile_names(profile)
    return [_profile_contract(c, profile) for c in contracts if c.name in allowed]


def _load_canonical(source: str = "auto") -> list[Contract]:
    """Канонический (dmo) список контрактов; кэш — по метке источника."""
    if source in _CACHE:
        return list(_CACHE[source])
    schema_path, registry_path, layers_path, label = _resolve_source(source)
    with open(schema_path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, list) or not raw:
        raise SpecError(f"contracts_schema.json пуст или не список: {schema_path}")
    registry = _read_csv_dicts(registry_path)
    layers = _read_layers(layers_path)

    contracts: list[Contract] = []
    seen: set[str] = set()
    for item in raw:
        name = (item.get("name") or "").strip()
        if not name:
            raise SpecError("контракт без имени в contracts_schema.json")
        if name in seen:
            raise SpecError(f"дубль имени инструмента в SDD: {name}")
        seen.add(name)
        reg = registry.get(name, {})
        c = Contract(
            name=name,
            input_schema=item.get("inputSchema") or {},
            access=item.get("access") or "",
            title=item.get("title") or "",
            description_source=item.get("description_source") or "",
            provenance=dict(item.get("provenance") or {}),
            registry=dict(reg),
            description=item.get("description") or "",
            annotations=dict(item.get("annotations") or {}),
            meta=dict(item.get("_meta") or {}),
            empty_schema_expected=bool(item.get("emptySchemaExpected")),
            profile_variants=dict(item.get("profileVariants") or {}),
        )
        contracts.append(c)

    # файлы Go по домену (после чтения доменных имён)
    for c in contracts:
        c.go_files = list(layers.get(c.domain_fn, [])) if c.domain_fn else []

    _CACHE[source] = contracts
    index = _HANDLER_MAP.setdefault("index", {})
    for c in contracts:
        h = (c.provenance.get("handler") or "").strip()
        if h:
            index[c.name] = h
    return list(contracts)


def by_name(source: str = "auto") -> dict[str, Contract]:
    return {c.name: c for c in load_contracts(source)}


def names(source: str = "auto") -> list[str]:
    return [c.name for c in load_contracts(source)]


def spec_origin(source: str = "auto") -> dict[str, Any]:
    """Провенанс загрузки: откуда читали, md5, счётчики."""
    schema_path, registry_path, layers_path, label = _resolve_source(source)
    contracts = load_contracts(source)
    base = SNAPSHOT_DIR if label == "snapshot" else (SOURCE_DIR or os.path.dirname(schema_path))
    domains = sorted({c.domain for c in contracts})
    modules = sorted({c.module for c in contracts})
    return {
        "source": label,
        "schema": os.path.relpath(schema_path, base),
        "schema_md5": _md5(schema_path),
        "registry": os.path.relpath(registry_path, base),
        "registry_md5": _md5(registry_path),
        "layers_present": os.path.exists(layers_path),
        "tools": len(contracts),
        "domains": len(domains),
        "modules": len(modules),
        "fields": sum(len(c.properties) for c in contracts),
        "read": sum(1 for c in contracts if c.access == "read"),
        "write": sum(1 for c in contracts if c.access == "write"),
    }
