"""Декларативный реестр инструментов (без литералов имён — только mcpg_spec).

Модуль домена (генерируется ``scripts/gen_tools.py``) вызывает
``register_from_spec(name, handler)``; всё остальное (схема, описание, доступ,
провенанс) берётся из контракта SDD по имени.
"""
from __future__ import annotations

import importlib
import os
import pkgutil
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable

import mcpg_spec
from mcpg_spec import Contract

from ..core.errors import ToolNotFoundError, ToolNotImplementedError

# `Callable[[...], ...]` индексируется только с PEP 585/PEP 585-обобщениями typing
# (Python ≥3.9); штатный тестовый контур продукта — Python 3.8,
# поэтому аннотация задана совместимой формой (проверено импортом под 3.8).
Handler = Callable


def stub_handler(name: str, args: dict[str, Any], ctx: Any) -> dict[str, Any]:
    """Заглушка обработчика: явно сообщает, что инструмент не реализован.

    Подключается через ``functools.partial(stub_handler, name)`` в
    ``register_from_spec``: сигнатура обработчика всегда ``(args, ctx)``.
    """
    raise ToolNotImplementedError(
        f"инструмент объявлен по SDD, но обработчик не реализован (В1-каркас): {name}",
        detail={"tool": name, "args": sorted(args)},
    )


@dataclass
class RegisteredTool:
    contract: Contract
    handler: Handler
    module: str
    # реализован ли обработчик по SDD (В1-6). ``None`` — определить по типу обработчика
    # (обратная совместимость со сгенерированными модулями-заглушками).
    implemented: bool | None = None
    meta: dict[str, Any] | None = None

    @property
    def name(self) -> str:
        return self.contract.name

    @property
    def is_stub(self) -> bool:
        if self.implemented is not None:
            return not self.implemented
        return isinstance(self.handler, partial) and self.handler.func is stub_handler

    def public(self) -> dict[str, Any]:
        return self.contract.to_public()


class ToolRegistry:
    """Сопоставление имя -> контракт SDD + обработчик."""

    def __init__(self, contracts: list[Contract] | None = None,
                 profile: str | None = None) -> None:
        self.profile = profile
        self._contracts = {c.name: c for c in (contracts or mcpg_spec.load_contracts())}
        self._tools: dict[str, RegisteredTool] = {}
        #: журнал пропущенных обработчиков (З-3е, F-1): профиль-подмножество
        self.skips: list[dict[str, str]] = []

    def is_subset_profile(self) -> bool:
        """Профиль — подмножество канона (``ro``): состав задан снимком оракула.

        Канон (``dmo``) и его база (``plain``) обязаны покрывать все 119
        контрактов, поэтому «обработчик без контракта» там остаётся ошибкой.
        """
        from mcpg_spec.loader import DEFAULT_PROFILE

        return self.profile not in (None, DEFAULT_PROFILE)

    def note_skip(self, module: str, handler_key: str, func: Any = None) -> None:
        """Записать пропуск обработчика вне профиля (не молча — с именем и модулем)."""
        self.skips.append({"module": module, "handler": handler_key,
                           "why": "write/no-contract outside profile"})

    # --- регистрация ---------------------------------------------------------
    def register_from_spec(
        self, name: str, handler: Handler, module: str = "", *, implemented: bool | None = None
    ) -> RegisteredTool:
        contract = self._contracts.get(name)
        if contract is None:
            raise ToolNotFoundError(f"инструмента нет в контрактах SDD: {name}")
        if name in self._tools:
            raise ValueError(f"повторная регистрация инструмента: {name}")
        tool = RegisteredTool(
            contract=contract, handler=handler, module=module, implemented=implemented
        )
        self._tools[name] = tool
        return tool

    def rebind(self, name: str, handler: Handler, module: str = "") -> RegisteredTool:
        """Привязать реализацию к уже зарегистрированному инструменту (З-3б).

        Нужна, когда инструмент сначала отдан заглушкой модуля-«носителя»
        (``unassigned``: контракт вне Go-домена), а затем домен, где Go его
        регистрирует, приносит обработчик. Контракт SDD не меняется — меняются
        обработчик и модуль регистрации.
        """
        existing = self._tools.get(name)
        if existing is None:
            return self.register_from_spec(name, handler, module, implemented=True)
        tool = RegisteredTool(
            contract=existing.contract, handler=handler, module=module, implemented=True
        )
        self._tools[name] = tool
        return tool

    def register_stub(self, name: str, module: str = "") -> RegisteredTool:
        """Заглушка инструмента; уже привязанный реализацией — не перетирается (З-3б).

        Модуль ``unassigned`` объявляет заглушки для всех «свободных» инструментов и
        регистрируется последним: без этой защиты заглушка перетирала (или роняла
        ``ValueError``) привязку домена, чьи инструменты лежат вне Go-домена
        (domain_map: ``(нет)``).
        """
        existing = self._tools.get(name)
        if existing is not None:
            return existing
        return self.register_from_spec(
            name, partial(stub_handler, name), module, implemented=False
        )

    # --- доступ --------------------------------------------------------------
    def names(self) -> list[str]:
        """Имена в порядке SDD (порядок контрактов), затем зарегистрированные вне SDD."""
        order = [n for n in self._contracts if n in self._tools]
        extra = [n for n in self._tools if n not in self._contracts]
        return order + extra

    def all(self) -> list[RegisteredTool]:
        return [self._tools[n] for n in self.names()]

    def get(self, name: str) -> RegisteredTool:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(f"неизвестный инструмент: {name}")
        return tool

    def spec_names(self) -> list[str]:
        """Имена контрактов текущего профиля (до регистрации — состав реестра)."""
        return list(self._contracts)

    def find(self, name: str) -> RegisteredTool | None:
        """Зарегистрированный инструмент или None (без исключения)."""
        return self._tools.get(name)

    def contracts(self) -> list[Contract]:
        return [self._contracts[n] for n in self._contracts]

    def contracts_of_module(self, module: str | tuple[str, ...]) -> list[Contract]:
        """Контракты SDD, относящиеся к модулю домена (порядок SDD сохраняется).

        ``module`` — имя или кортеж имён: домен может охватывать контракты
        нескольких модулей (З-3б: домен ``alerting`` = ``alerting`` +
        ``unassigned``, т.к. 4 из 6 инструментов объявлены вне ``AddAlertingTools``).
        """
        modules = (module,) if isinstance(module, str) else tuple(module)
        return [c for c in self._contracts.values() if c.module in modules]

    def describe(self, name: str) -> dict[str, Any]:
        return self.get(name).public()

    def public_list(self) -> list[dict[str, Any]]:
        return [t.public() for t in self.all()]

    def missing(self) -> list[str]:
        """Инструменты SDD, для которых нет модуля/обработчика."""
        return [n for n in self._contracts if n not in self._tools]

    def unimplemented(self) -> list[str]:
        """Инструменты, отдаваемые заглушкой (обработчик ещё не реализован, В1-6)."""
        return [t.name for t in self.all() if t.is_stub]

    def implemented(self) -> list[str]:
        """Инструменты с реальным обработчиком."""
        return [t.name for t in self.all() if not t.is_stub]

    def module_stats(self) -> dict[str, dict[str, int]]:
        """Разбивка по модулю регистрации: ``{"impl": n, "stub": n}``.

        Считается по МОДУЛЮ (кто зарегистрировал инструмент), а не по модулю
        контракта: домен ``alerting`` реализовал ``manageRules*``, но ``unassigned``
        держит заглушки на контракты, которые Go регистрирует в других файлах.
        Профиль-подмножество (``ro``) заглушек не ставит: там заглушки только в
        модулях, которые их объявляют сами.
        """
        out: dict[str, dict[str, int]] = {}
        for t in self.all():
            mod = t.module or ""
            bucket = out.setdefault(mod, {"impl": 0, "stub": 0})
            bucket["stub" if t.is_stub else "impl"] += 1
        return out

    def handler_keys(self) -> list[str]:
        """Ключи привязки реализации к контракту (го-обработчики), по реестру.

        Контракт рабочего слоя: модуль домена сопоставляет реализацию с контрактом
        **по имени Go-обработчика**, а не по литералу имени инструмента (SDD §7).
        """
        return [t.contract.go_handler for t in self.all()]

    def stats(self) -> dict[str, int]:
        stubs = sum(1 for t in self._tools.values() if t.is_stub)
        return {
            "spec_tools": len(self._contracts),
            "registered": len(self._tools),
            "stubs": stubs,
            "missing": len(self.missing()),
        }

    # --- вызов ---------------------------------------------------------------
    def call(self, name: str, args: dict[str, Any], ctx: Any) -> dict[str, Any]:
        # контекст вызова: имя инструмента из контракта (без литералов в доменах)
        call_args = dict(args or {})
        call_args["__tool__"] = name
        call_args["__contract__"] = self.get(name).contract
        return self.get(name).handler(call_args, ctx)


def _iter_domain_modules() -> list[str]:
    """Модули ``mcpg.tools.<module>`` из сгенерированного реестра ``_generated``.

    Реестр генерируется ``scripts/gen_tools.py`` из контрактов SDD; если его нет
    (свежий клон без прогона этапа 3) — сканирование пакета как фолбэк.
    """
    import mcpg.tools as pkg

    try:
        from ._generated import DOMAIN_MODULES

        return [f"{pkg.__name__}.{name}" for name in DOMAIN_MODULES]
    except ImportError:
        base = os.path.dirname(os.path.abspath(pkg.__file__))
        out = []
        for info in pkgutil.iter_modules([base]):
            if info.name.startswith("_") or info.name == "registry":
                continue
            out.append(f"{pkg.__name__}.{info.name}")
        return sorted(out)


def load_all(registry: ToolRegistry | None = None) -> ToolRegistry:
    """Импортировать все модули доменов и вернуть реестр."""
    reg = registry or ToolRegistry()
    for mod_name in _iter_domain_modules():
        module = importlib.import_module(mod_name)
        register = getattr(module, "register", None)
        if not callable(register):
            continue
        register(reg, module.__name__)
    return reg


_default: ToolRegistry | None = None
_defaults: dict[str, ToolRegistry] = {}


def default_registry(profile: str | None = None) -> ToolRegistry:
    """Реестр по умолчанию (ленивая загрузка всех доменов).

    ``profile`` — режим запуска продукта (З-3е, F-2): ``None`` — канон ``dmo``.
    Кэшируется по профилю: реестр каждого профиля собирается отдельно.
    """
    global _default, _defaults
    if profile is None:
        if _default is None:
            _default = load_all()
        return _default
    if profile not in _defaults:
        contracts = mcpg_spec.load_contracts(profile=profile)
        _defaults[profile] = load_all(ToolRegistry(contracts, profile=profile))
    return _defaults[profile]
