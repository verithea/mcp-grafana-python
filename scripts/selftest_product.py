#!/usr/bin/env python3
"""Selftest продукта mcpg (проверяет ПРОДУКТ, не конвейер; ср. selftest_pipeline.py).

Проверки (без сети, без pytest — чистый stdlib ``unittest``):
    S1  компиляция пакетов mcpg и mcpg_spec
    S2  контракты SDD загружаются; required ⊆ properties, имена уникальны
    S3  ``--list-tools`` == контракты; каждая строка tools_registry.csv зарегистрирована (K3.1/P-3)
    S4  каждый инструмент зарегистрирован; вызов даёт NotImplementedError (заглушка)
    S5  ``--describe`` каждого инструмента = схема из контракта SDD
    S6  ядро: url-validate, redirect-guard, orgid, caller-auth, validate_args
    S7  MCP stdio: initialize / tools/list / tools/call (заглушка -> isError)
    S8  клиенты на фейковом opener: путь Prometheus-resources, порядок путей Loki,
        redirect-guard блокирует cross-origin, org-заголовок проставляется
    S9  в mcpg/tools/*.py нет литералов имён инструментов (P-4)
    S4c манифест "что обязано быть реализовано" == факт (expected_implemented.json)
    S4d guard З-1: реализованный модуль домена не перезаписывается — прогон ОТКАЗЫВАЕТ
    S4e маркер emptySchemaExpected (К-10): есть у всех контрактов, true у трёх (база — plain)

Использование:
    python3 scripts/selftest_product.py [--json]
Код возврата: 0 — все проверки прошли.
"""
from __future__ import annotations

import argparse
import importlib
import io
import json
import os
import py_compile
import shutil
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
PRODUCT = os.path.dirname(_HERE)
if PRODUCT not in sys.path:
    sys.path.insert(0, PRODUCT)


# ---- helpers (после sys.path-блока, на уровне модуля) ----

def _oracle_names(profile: str) -> set[str]:
    """Состав инструментов из снимка оракула:
    PRODUCT/mcpg_spec/snapshot/oracle/tools_oracle_<profile>.json."""
    path = os.path.join(
        PRODUCT, "mcpg_spec", "snapshot", "oracle",
        f"tools_oracle_{profile}.json",
    )
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {item if isinstance(item, str) else item["name"] for item in data}


def _profile_contracts(profile: str):
    import mcpg_spec
    return mcpg_spec.load_contracts(profile=profile)


def _profiles():
    from mcpg_spec import loader
    return loader.PROFILES


# --- S10 / T-1 / K3-4: профиль как режим запуска (З-3е) -----------------------


class ProfileBuildTests(unittest.TestCase):
    """Сборка сервера под КАЖДЫМ профилем (T-1) и точка `_meta` (K3-4).

    T-1: ``load_all(ToolRegistry(load_contracts(profile)))`` — сервер собирается
    под каждым профилем; числа берутся из контрактов, реестра и снимков оракула,
    ``missing`` = 0; имена пропусков вне ``ro`` сверяются с явным перечнем —
    «пропуск» не маскирует ошибку.
    F-1 (красное до фикса): 5 модулей падали на ``register_impls``.
    """

    #: операции записи для T-F4: MCP ToolAnnotations.operation + write-глаголы Grafana
    WRITE_OPS = {"update", "create", "delete", "write", "insert", "upsert",
                 "patch", "put", "post", "replace", "remove"}

    #: пропуски вне профиля `ro` — перечень (модуль-контракта → Go-обработчики)
    RO_EXPECTED_SKIPS = {
        "alerting": ["manageRoutingWrite", "manageRulesReadWrite",
                     "manageSilencesReadWrite"],
        "datasource": ["createDatasource", "updateDatasource"],
        "folder": ["createFolder"],
        # 09.12: домен incident реализован — вне ro остаются три write-обработчика
        "incident": ["addActivityToIncident", "createIncident", "updateIncident"],
        # 09.12: аннотации write реализованы — вне ro те же три write-обработчика
        "annotation": ["createAnnotation", "deleteAnnotation", "updateAnnotation"],
        # 09.12: update_dashboard реализован — в ro write-обработчика нет вовсе
        "dashboard": ["updateDashboard"],
        # В4-пакет1 (2026-10-23): on_call в ro без write-инструмента (7 из 8);
        # остальные 7 обработчиков привязываются реализацией, поэтому в skips
        # попадает только write-ключ.
        # issue #11: write-инструменты notebooks/error_tracking вне ro
        "notebook": ["createNotebook", "updateNotebook", "deleteNotebook"],
        "error_tracking": ["errorTrackingProjectsWrite", "errorTrackingSourcemapsWrite",
                          "errorTrackingHeatmapsWrite", "errorTrackingErrorsWrite"],
        # influx_db может писать (DELETE/DROP, to()) — вне ro
        "influx_db": ["queryInfluxDB"],
        # установка плагина — write
        "plugin": ["installPlugin"],
        # assistant может менять стек — write
        "assistant": ["askAssistant"],
        # save_chart — write; render_grafana_app вне ro-оракула
        "rendering": ["saveChart", "renderGrafanaApp"],
        "on_call": ["updateAlertGroup"],
        "snapshot": ["createSnapshot", "deleteSnapshot"],
        "sql": ["querySQLHandler"],
        "new_datasource_values": ["queryDatasourceValues"],
    }

    @staticmethod
    def _mod(module):
        """Имя модуля-контракта по имени python-модуля домена.

        Домен может охватывать несколько модулей-контрактов (``alerting`` =
        ``("alerting", "unassigned")``), имя python-модуля берётся последним.
        """
        if isinstance(module, str):
            mods = [module]
        else:
            mods = list(module)
        out = []
        for m in mods:
            m = str(m).strip(" ()'\"")
            out.append(m.split(".", 2)[2] if m.startswith("mcpg.tools.") else m)
        return out

    @staticmethod
    def _build(profile):
        # сброс кэшей: реестры разных профилей не должны «протекать» друг в друга
        import mcpg.tools.registry as _reg

        _reg._default = None
        _reg._defaults.clear()
        import mcpg_spec
        from mcpg.tools.registry import ToolRegistry, load_all

        contracts = mcpg_spec.load_contracts(profile=profile)
        return load_all(ToolRegistry(contracts, profile=profile)), contracts

    def test_t1_server_builds_under_every_profile(self):
        # числа и состав не зашиты: контракты берутся из контрактов,
        # состав — из снимка оракула. Удаление контракта ловится
        # сверкой с оракулом; добавление без обработчика даёт заглушку
        # и тест не падает.
        canonical_names = {c.name for c in _profile_contracts("dmo")}
        for profile in _profiles():
            reg, contracts = self._build(profile)
            names = {c.name for c in contracts}
            self.assertEqual(len(names), len(contracts),
                             f"{profile}: дубликаты имён в контрактах")
            oracle = _oracle_names(profile)
            self.assertEqual(oracle - names, set(),
                             f"{profile}: состав контрактов разошёлся со снимком")
            st = reg.stats()
            self.assertEqual(st["registered"], len(contracts),
                             f"{profile}: зарегистрировано")
            self.assertEqual(st["missing"], 0, f"{profile}: missing")
            self.assertEqual(set(reg.names()), names,
                             f"{profile}: реестр != контракты")
            impl = reg.implemented()
            stubs = reg.unimplemented()
            self.assertEqual(len(impl) + len(stubs), len(contracts),
                             f"{profile}: арифметика реализаций и заглушек")
            self.assertEqual(st["stubs"], len(stubs),
                             f"{profile}: число заглушек в stats")
            if names == canonical_names:
                # канонический профиль обязан привязать все обработчики;
                # фильтрованный (oracle ⊂ канон) штатно пропускает лишние
                self.assertEqual([s["handler"] for s in reg.skips], [],
                                 f"{profile}: неожиданные пропуски канона")
            self.assertEqual(set(reg.names()), oracle,
                             f"{profile}: реестр != снимок оракула")

    def test_default_profile_matches_upstream_report(self):
        """default = 88 имён из отчёта v2.10.0; снимок сверяется с отчётом.

        Мутант «удалить инструмент из снимка default» ловится: отчёт —
        независимый источник, а не тот же JSON.
        """
        # отчёт может лежать внутри корня продукта (публичная раскладка) или
        # уровнем выше (раскладка с отдельным каталогом продукта)
        report_name = "upstream-v2.10.0-default-tools.json"
        candidates = [
            os.path.join(PRODUCT, "pipeline", "reports", report_name),
            os.path.join(os.path.dirname(PRODUCT), "pipeline", "reports", report_name),
        ]
        report_path = next((p for p in candidates if os.path.isfile(p)), candidates[0])
        with open(report_path, encoding="utf-8") as fh:
            report = {name for name in json.load(fh)["tools"]}
        self.assertEqual(_oracle_names("default"), report,
                         "снимок default разошёлся с отчётом v2.10.0")

    def test_default_disable_write_is_subset_of_ro(self):
        """default-ro = default ∩ ro (пересечение по снимкам, без имён в коде)."""
        self.assertEqual(
            _oracle_names("default-ro"),
            _oracle_names("default") & _oracle_names("ro"),
            "default-ro не равен пересечению default и ro")

    def test_t1_ro_skips_are_exactly_expected(self):
        reg, _ = self._build("ro")
        got = {}
        for s in reg.skips:
            for m in self._mod(s["module"]):
                got.setdefault(m, []).append(s["handler"])
        got = {k: sorted(v) for k, v in got.items()}
        want = {k: sorted(v) for k, v in self.RO_EXPECTED_SKIPS.items()}
        self.assertEqual(got, want, "состав/модули пропусков вне ro разошёлся")
        oracle = _oracle_names("ro")
        self.assertEqual(set(reg.names()), oracle,
                         "ro: реестр = снимок оракула")
        self.assertEqual(len(reg.implemented()) + len(reg.unimplemented()),
                         len(oracle),
                         "ro: арифметика реализаций и заглушек")

    def test_t1_canon_still_raises_on_extra_handler(self):
        from mcpg.tools import _util
        from mcpg.tools.registry import ToolRegistry

        calls = []

        class _Reg(ToolRegistry):
            def contracts_of_module(self, module):
                class _C:
                    def __init__(self, name, handler):
                        self.name = name
                        self.go_handler = handler

                return [_C("a", "handlerA")]

            def register_from_spec(self, name, func, module, implemented=None):
                if name not in calls:
                    calls.append(name)

        def h(args, ctx):
            return {}

        with self.assertRaises(_util.ToolError):
            _util.register_impls(_Reg(profile="dmo"), "dom",
                                 {"handlerA": h, "extraWrite": h})
        reg = _Reg(profile="ro")
        _util.register_impls(reg, "dom", {"handlerA": h, "extraWrite": h})
        self.assertEqual([s["handler"] for s in reg.skips], ["extraWrite"])
        self.assertEqual(calls, ["a"])

    def test_f2_profile_reaches_config_registry_cli(self):
        import mcpg.tools.registry as _reg
        from mcpg.core.flags import CoreFlags

        flags = CoreFlags.parse(["--disable-write"])
        cfg = flags.to_config(env={})
        self.assertEqual(cfg.profile, "ro", "--disable-write должен давать профиль ro")
        flags = CoreFlags.parse(["--profile", "plain"])
        self.assertEqual(flags.to_config(env={}).profile, "plain")
        self.assertEqual(CoreFlags.parse([]).to_config(env={}).profile, "dmo")
        flags_default = CoreFlags.parse(["--profile", "default"])
        self.assertEqual(flags_default.to_config(env={}).profile, "default")
        flags_default_ro = CoreFlags.parse(["--profile", "default", "--disable-write"])
        self.assertEqual(flags_default_ro.to_config(env={}).profile, "default-ro")
        # сервер берёт реестр своего профиля
        from mcpg.server import McpServer

        _reg._default = None
        _reg._defaults.clear()
        srv = McpServer(flags.to_config(env={}))
        canonical = _profile_contracts("dmo")
        self.assertEqual(set(srv.registry.names()), {c.name for c in canonical},
                         "сервер dmo: реестр = канонические контракты")
        ro = McpServer(CoreFlags.parse(["--profile", "ro"]).to_config(env={}))
        self.assertEqual(set(ro.registry.names()), _oracle_names("ro"),
                         "сервер ro: реестр = снимок оракула")
        try:
            ro.registry.get("create_folder")
        except Exception:
            pass
        self.assertNotIn("create_folder", ro.registry.names(),
                         "write-инструмент не должен попадать в реестр ro")

    def test_t_f4_ro_public_declaration_has_no_write(self):
        """T-F4 (2026-10-22): профиль ``ro`` объявляет только read-инструменты.

        Регресс снятого F-4: для **каждого** инструмента профиля ``ro`` в публичном
        объявлении (``tools/list`` — ``RegisteredTool.public()``) нет операций
        записи: ``annotations.readOnlyHint is True``, ``access == "read"`` и в
        ``annotations.operation`` нет write-операций (``operation.enum`` вне
        ``_WRITE_OPS``).

        Мутант-фикстура (красное доказательство, ``MCPG_SELFTEST_RED=T-F4``):
        объявление одного инструмента ``ro`` возвращается к прежнему dmo-виду
        (``access=write``, ``readOnlyHint=False``, ``operation.enum=[update]``);
        тест обязан упасть. Прод-код не трогается — подмена живёт только в
        контексте теста и снимается в ``finally``.
        """
        reg = self._build("ro")[0]

        def _offenders():
            out = []
            for t in reg.all():
                pub = t.public()
                ann = pub.get("annotations") or {}
                ops = ((ann.get("operation") or {}).get("enum") or [])
                if isinstance(ops, str):
                    ops = [ops]
                write_ops = [o for o in ops if str(o).lower() in self.WRITE_OPS]
                if (ann.get("readOnlyHint") is not True
                        or t.contract.access != "read" or write_ops):
                    out.append({"tool": t.name,
                                "readOnlyHint": ann.get("readOnlyHint"),
                                "access": t.contract.access,
                                "write_ops": write_ops})
            return out

        self.assertEqual(len(reg.names()), len(_oracle_names("ro")),
                         "профиль ro: состав != снимок оракула")
        if os.environ.get("MCPG_SELFTEST_RED") == "T-F4":
            victim = reg.all()[0]
            saved = (victim.contract.access, dict(victim.contract.annotations))
            victim.contract.access = "write"
            victim.contract.annotations = {"readOnlyHint": False,
                                           "operation": {"enum": ["update"]}}
            try:
                offenders = _offenders()
            finally:
                victim.contract.access, victim.contract.annotations = saved
            self.assertNotEqual(offenders, [], "МУТАНТ не пойман: регресс T-F4 слеп")
            raise AssertionError(
                f"МУТАНТ пойман (ожидаемо): write-объявление вернулось в ro, "
                f"нарушений {len(offenders)}: {offenders}")
        self.assertEqual(_offenders(), [], "в профиле ro есть write-объявления")

    def test_k3_4_meta_only_in_util(self):
        tools_dir = os.path.join(PRODUCT, "mcpg", "tools")
        offenders = []
        for name in sorted(os.listdir(tools_dir)):
            if not name.endswith(".py") or name in ("_util.py", "__init__.py"):
                continue
            with open(os.path.join(tools_dir, name), encoding="utf-8") as f:
                if '"_meta"' in f.read():
                    offenders.append(name)
        self.assertEqual(offenders, [], "`_meta` дописывается в обход _util")

    def test_k3_4_tempo_meta_still_in_envelope(self):
        from mcpg.tools import tempo

        out = tempo._result("{}", "trace", "json", {})
        self.assertEqual(out["_meta"], {"type": "trace", "encoding": "json"})
        self.assertEqual(json.loads(json.loads(out["content"][0]["text"])), {})
        out = tempo._result("{}", "trace", "json", {})
        self.assertNotIn("_meta", out["content"][0], "_meta не в общем конверте")


# --- S1..S5, S9: статические/контрактные проверки -----------------------------


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import mcpg_spec

        cls.spec = mcpg_spec

    def test_s1_compile(self):
        import compileall

        self.assertTrue(compileall.compile_dir(os.path.join(PRODUCT, "mcpg"), quiet=2))
        self.assertTrue(compileall.compile_dir(os.path.join(PRODUCT, "mcpg_spec"), quiet=2))

    def test_s2_contracts(self):
        """Все контракты валидны: type=="object", required ⊆ properties;
        имена уникальны; набор покрыт оракулом как подмножество."""
        contracts = self.spec.load_contracts()
        self.assertTrue(contracts, "контракты пусты")
        names = [c.name for c in contracts]
        self.assertEqual(len(names), len(set(names)), "имена контрактов не уникальны")
        # число контрактов не литерал — сверяем с оракулом как подмножество
        self.assertTrue(set(_oracle_names("dmo")) <= set(names))
        for c in contracts:
            self.assertEqual(c.input_schema.get("type"), "object", c.name)
            self.assertTrue(set(c.required) <= set(c.properties), c.name)

    def test_s3_list_tools_matches_registry(self):
        """list_tools == контракты; инструменты из CSV обязаны быть
        зарегистрированы, новые контракты вне CSV допустимы (заглушки апстрима)."""
        from mcpg.testing.schemas import diff_tool_names, parse_registry_names
        from mcpg.tools.registry import default_registry

        _schema, reg_path, _layers, _label = self.spec.loader._resolve_source("auto")
        expected = [c.name for c in self.spec.load_contracts()]
        actual = default_registry().names()
        self.assertEqual(diff_tool_names(expected, actual),
                         {"missing": [], "extra": []})
        csv_names = parse_registry_names(reg_path)
        # CSV → реестр обязательно; реестр → CSV не обязательно
        self.assertEqual(set(csv_names) - set(actual), set())

    def test_s4_all_registered_and_stub(self):
        """S-4 (ред. 2026-10-20): все инструменты SDD зарегистрированы.

        Каждый контракт даёт ровно один зарегистрированный инструмент;
        контракт без регистрации — «missing», расхождение имён — ошибка.
        Заглушек не больше, чем нереализованных инструментов; каждый
        инструмент либо реализован, либо заглушка (третьего состояния нет).
        Заглушка обязана отвечать ``ToolNotImplementedError`` — проверяется
        для каждой найденной; у реализации контракт не ``None``.
        """
        from mcpg.core.errors import ToolNotImplementedError
        from mcpg.tools.registry import default_registry

        reg = default_registry()
        contracts = self.spec.load_contracts()
        self.assertEqual(reg.missing(), [])
        self.assertEqual(set(reg.names()), {c.name for c in contracts})
        stubs = [t for t in reg.all() if t.is_stub]
        impl = [t for t in reg.all() if not t.is_stub]
        # каждый инструмент — ровно в одном из двух состояний
        self.assertEqual(len(stubs) + len(impl), len(contracts))
        for t in stubs:
            with self.assertRaises(ToolNotImplementedError):
                reg.call(t.name, {}, object())
        # заглушка не маскирует реализованный инструмент: у зарегистрированной
        # реализации контракт есть
        for t in impl:
            self.assertIsNotNone(t.contract, t.name)

    def test_s4b_progress_report(self):
        """S-4a: прогресс В1-6 по доменам (не приёмка, а отчётность; не валит прогон)."""
        from mcpg.tools.registry import default_registry

        reg = default_registry()
        by_domain: dict[str, list[str]] = {}
        for t in reg.all():
            by_domain.setdefault(t.contract.domain, []).append(
                "impl" if not t.is_stub else "stub")
        total = len(reg.names())
        done = sum(1 for v in by_domain.values() for s in v if s == "impl")
        print(f"\n  S-4a В1-6: реализовано {done}/{total}; "
              f"доменов полностью — "
              f"{sum(1 for v in by_domain.values() if all(s == 'impl' for s in v))}"
              f"/{len(by_domain)}")

    def test_s5_describe_matches_contract(self):
        from mcpg.tools.registry import default_registry

        reg = default_registry()
        for t in reg.all():
            pub = reg.describe(t.name)
            self.assertEqual(pub["name"], t.name)
            self.assertEqual(pub["inputSchema"], t.contract.input_schema)

    def test_s9_no_tool_name_literals_in_tools(self):
        """S-9 (ред. 2026-10-20): в доменах нет литералов имён инструментов.

        Правило SDD §7: домен привязывает реализацию к контракту по **имени
        Go-обработчика** (``HANDLERS[contract.go_handler]``), имя MCP-инструмента
        приходит из контракта. Разрешено:
          * константа, равная имени модуля (это имя модуля, а не инструмента);
          * ключ словаря реализаций, совпадающий с Go-обработчиком зарегистрированного
            контракта (``apiRequest`` и т. п. — это не имя инструмента в ``tools/list``).
        Всё прочее — нарушение.
        """
        import ast

        tools_dir = os.path.join(PRODUCT, "mcpg", "tools")
        names = set(self.spec.names())
        from mcpg.tools.registry import default_registry

        handler_keys = {k for k in default_registry().handler_keys() if k}
        offenders = []
        for fn in sorted(os.listdir(tools_dir)):
            rel = fn[:-3] if fn.endswith(".py") else ""
            if not fn.startswith("_") and fn.endswith(".py"):
                path = os.path.join(tools_dir, fn)
                with open(path, encoding="utf-8") as fh:
                    tree = ast.parse(fh.read())
                for node in ast.walk(tree):
                    if (
                        isinstance(node, ast.Constant)
                        and node.value in names
                        and node.value != rel
                        and node.value not in handler_keys
                    ):
                        offenders.append((fn, node.lineno, node.value))
        self.assertEqual(offenders, [])

    def test_s9b_handler_keys_are_go_handlers(self):
        """S-9a: ключи ``HANDLERS`` доменов — только Go-обработчики своих контрактов."""
        import ast

        tools_dir = os.path.join(PRODUCT, "mcpg", "tools")
        for fn in sorted(os.listdir(tools_dir)):
            if fn.startswith("_") or not fn.endswith(".py"):
                continue
            path = os.path.join(tools_dir, fn)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in tree.body:
                if not isinstance(node, ast.Assign):
                    continue
                if not any(isinstance(t, ast.Name) and t.id == "HANDLERS" for t in node.targets):
                    continue
                if not isinstance(node.value, ast.Dict):
                    continue
                for key in node.value.keys:
                    if isinstance(key, ast.Constant):
                        self.assertNotIn(
                            key.value, self.spec.names(),
                            f"{fn}: ключ HANDLERS — имя MCP-инструмента, нужен Go-обработчик")
                        self.assertTrue(
                            str(key.value)[:1].islower() and "_" not in str(key.value),
                            f"{fn}: ключ HANDLERS {key.value!r} не похож на имя Go-обработчика")


# --- S6: ядро ----------------------------------------------------------------


class CoreTests(unittest.TestCase):
    def test_s6_url_validate(self):
        from mcpg.core.url_validate import InvalidGrafanaURLError, validate_grafana_url

        self.assertEqual(validate_grafana_url("https://g.example.com/"), "https://g.example.com")
        for bad in ("", "/foo", "javascript:alert(1)", "http://", "http://u:p@h"):
            with self.assertRaises(InvalidGrafanaURLError, msg=bad):
                validate_grafana_url(bad)

    def test_s6_redirect_guard(self):
        from mcpg.core.errors import BackendError
        from mcpg.core.redirect_guard import check_redirect, same_origin

        self.assertTrue(same_origin("https://a.example:443/x", "https://a.example/y"))
        self.assertFalse(same_origin("https://a.example", "https://b.example"))
        check_redirect("https://a.example/x", "https://a.example/y")
        with self.assertRaises(BackendError):
            check_redirect("https://a.example/x", "https://evil.example/y")
        check_redirect("https://a.example/x", "https://evil.example/y", allow_cross_origin=True)

    def test_s6_orgid(self):
        from mcpg.core.config import Config
        from mcpg.core.errors import SchemaError
        from mcpg.core.orgid import inject_org_id_property, resolve_org_id

        static = Config(url="http://g", org_id=2)
        self.assertEqual(resolve_org_id(static, {"orgId": 7}), 2)
        dynamic = Config(url="http://g", org_id=2, dynamic_multi_org=True)
        self.assertEqual(resolve_org_id(dynamic, {"orgId": 7}), 7)
        self.assertEqual(resolve_org_id(dynamic, {}), 2)
        with self.assertRaises(SchemaError):
            resolve_org_id(dynamic, {"orgId": "abc"})
        schema = inject_org_id_property({"type": "object", "properties": {}})
        self.assertIn("orgId", schema["properties"])

    def test_s6_caller_auth(self):
        from mcpg.core.auth import CallerAuth, grafana_auth_headers
        from mcpg.core.config import Config
        from mcpg.core.errors import AuthError

        ca = CallerAuth(expected="secret")
        cleaned = ca.authenticate({"Authorization": "Bearer secret", "X-Other": "1"})
        self.assertNotIn("Authorization", cleaned)
        for hdr in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic xx"}):
            with self.assertRaises(AuthError):
                ca.authenticate(hdr)
        with self.assertRaises(AuthError):
            CallerAuth(expected="").authenticate({"Authorization": "Bearer x"})
        self.assertTrue(grafana_auth_headers(Config(api_key="k"))["Authorization"].startswith("Bearer "))
        self.assertTrue(grafana_auth_headers(Config(basic_user="u", basic_password="p"))["Authorization"].startswith("Basic "))
        self.assertEqual(grafana_auth_headers(Config()), {})

    def test_s6_validate_args(self):
        from mcpg.core.errors import SchemaError
        from mcpg.core.validate import validate_args

        schema = {
            "type": "object",
            "properties": {
                "a": {"type": "string"},
                "n": {"type": "integer"},
                "e": {"type": "string", "enum": ["x", "y"]},
            },
            "required": ["a"],
            "additionalProperties": False,
        }
        self.assertEqual(validate_args(schema, {"a": "q", "n": 1}), {"a": "q", "n": 1})
        for bad in ({}, {"a": 1}, {"a": "q", "e": "z"}, {"a": "q", "zzz": 1}, {"a": "q", "n": True}):
            with self.assertRaises(SchemaError, msg=str(bad)):
                validate_args(schema, bad)

    def test_s6_client_cache_singleflight(self):
        import threading

        from mcpg.core.cache_util import ClientCache, cache_key
        from mcpg.core.config import Config

        cache = ClientCache()
        calls = []

        def factory():
            calls.append(1)
            return object()

        secret = "SECRET-TOKEN-123456"
        key = cache_key(Config(url="http://g", api_key=secret), 1)
        self.assertNotIn(secret, str(key))
        out = []
        threads = [threading.Thread(target=lambda: out.append(cache.get_or_create(key, factory)))
                   for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(len({id(o) for o in out}), 1)


# --- S7: MCP stdio -----------------------------------------------------------


class ServerTests(unittest.TestCase):
    def _server(self, **cfgkw):
        from mcpg.core.config import Config
        from mcpg.server import McpServer

        cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1, **cfgkw)
        return McpServer(cfg)

    def test_s7_stdio_session(self):
        srv = self._server()
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "query_prometheus", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "no_such_tool", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "ping"},
        ]
        stdin = io.StringIO("\n".join(json.dumps(x) for x in lines) + "\n")
        stdout = io.StringIO()
        rc = srv.serve(stdin, stdout)
        self.assertEqual(rc, 0)
        out = [json.loads(x) for x in stdout.getvalue().splitlines()]
        self.assertEqual(len(out), 5)  # notification без ответа
        self.assertEqual(out[0]["result"]["serverInfo"]["name"], "mcpg")
        self.assertEqual(len(out[1]["result"]["tools"]), len(srv.registry.names()))
        # пустые аргументы -> SchemaError -> JSON-RPC error -32602 (без обязательного поля)
        self.assertEqual(out[2]["error"]["code"], -32602)
        self.assertTrue(out[2]["error"]["data"]["code"] == "schema_error")
        call = srv.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                           "params": {"name": "query_prometheus",
                                      "arguments": {"datasourceUid": "u", "expr": "up",
                                                    "endTime": "now"}}})
        # S-7 (ред. 2026-10-20): проверяем **конверт** ответа домена, а не статус
        # реализации — с приходом реализаций (В1-6) ответ может быть бизнес-ошибкой,
        # и это тоже корректный `tools/call`. Заглушки отдельно проверяет S-4/S-4a.
        self.assertIn("content", call["result"])
        self.assertIn("text", call["result"]["content"][0])
        self.assertEqual(out[3]["error"]["code"], -32602)
        self.assertEqual(out[4]["result"], {})

    def test_s7_dynamic_org_schema(self):
        srv = self._server(dynamic_multi_org=True)
        res = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tool = next(t for t in res["result"]["tools"] if t["name"] == "query_prometheus")
        self.assertIn("orgId", tool["inputSchema"]["properties"])


# --- S8: клиенты на фейковом opener ------------------------------------------


class ClientsTests(unittest.TestCase):
    def test_s8_prometheus_path(self):
        from mcpg.clients.prometheus import PrometheusClient
        from mcpg.core.config import Config
        from mcpg.testing.mocks import MockTransport

        cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=3)
        mt = MockTransport(cfg)
        cli = PrometheusClient(cfg, mt.transport)
        cli.query("prom-uid", "up", time="1")
        req = mt.requests[0]
        self.assertIn("/api/datasources/uid/prom-uid/resources/api/v1/query", req.url)
        self.assertEqual(req.headers.get("X-Grafana-Org-Id"), "3")
        self.assertTrue(req.headers.get("Authorization", "").startswith("Bearer "))

    def test_s8_loki_path_order(self):
        from mcpg.clients.loki import LokiClient
        from mcpg.core.config import Config

        cfg = Config(url="http://grafana.test:3000")
        paths = LokiClient(cfg).path_candidates("loki-uid", "query_range")
        self.assertIn("/api/datasources/proxy/uid/loki-uid/", paths[0])
        self.assertIn("/api/datasources/uid/loki-uid/resources/", paths[1])

    def test_s8_redirect_guard_blocks_cross_origin(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.core.config import Config
        from mcpg.core.errors import BackendError
        from mcpg.testing.mocks import MockTransport

        def responder(req):
            if req.url.startswith("http://grafana.test"):
                return HttpResponse(302, {"location": "https://evil.example/x"}, b"", req.url)
            return HttpResponse(200, {}, b"{}", req.url)

        cfg = Config(url="http://grafana.test:3000")
        mt = MockTransport(cfg, responder)
        from mcpg.clients.grafana import GrafanaClient

        with self.assertRaises(BackendError):
            GrafanaClient(cfg, mt.transport).health()
        # с разрешением — идёт вслед (2 запроса)
        cfg2 = Config(url="http://grafana.test:3000", allow_cross_origin_redirects=True)
        mt2 = MockTransport(cfg2, responder)
        GrafanaClient(cfg2, mt2.transport).health()
        self.assertEqual(len(mt2.requests), 2)

    def test_s8_backend_error_status(self):
        from mcpg.clients.grafana import GrafanaClient
        from mcpg.clients.transport import HttpResponse
        from mcpg.core.config import Config
        from mcpg.core.errors import BackendError
        from mcpg.testing.mocks import MockTransport

        cfg = Config(url="http://grafana.test:3000")
        mt = MockTransport(cfg, lambda req: HttpResponse(404, {}, b'{"message":"nf"}', req.url))
        with self.assertRaises(BackendError) as ctx:
            GrafanaClient(cfg, mt.transport).dashboard_by_uid("abc")
        self.assertEqual(ctx.exception.status, 404)


# --- S4c: манифест реализованных доменов (задание З-3) -----------------------


class ImplementationManifestTests(unittest.TestCase):
    """S-4c: фактически реализованные домены == манифест ``expected_implemented.json``.

    Манифест — единственный источник «что обязано быть реализовано». Тест падает,
    если факт разошёлся с манифестом в любую сторону:
      * в реестре есть реализованный домен, которого нет в манифесте;
      * домен объявлен в манифесте, но остался заглушкой (``register_stub``) или
        отсутствует как модуль;
      * есть домен из манифеста, а общего ``mcpg/tools/_util.py`` нет;
      * модуль домена из манифеста меньше ``min_implemented_bytes`` (порог отделяет
        каркас 1,5–1,8 КБ от реализации);
      * модуль из манифеста содержит запрещённые маркеры заглушки.
    """

    MANIFEST = os.path.join(PRODUCT, "mcpg", "tools", "expected_implemented.json")
    TOOLS_DIR = os.path.join(PRODUCT, "mcpg", "tools")
    DEFAULT_MIN_BYTES = 2500

    @classmethod
    def setUpClass(cls):
        cls.manifest = None
        cls.manifest_error = None
        try:
            with open(cls.MANIFEST, encoding="utf-8") as fh:
                cls.manifest = json.load(fh)
        except (OSError, ValueError) as exc:  # манифеста нет / битый JSON
            cls.manifest_error = f"{type(exc).__name__}: {exc}"

    def _expected(self) -> list[str]:
        self.assertIsNone(
            self.manifest_error,
            f"манифест {os.path.relpath(self.MANIFEST, PRODUCT)} не читается: "
            f"{self.manifest_error}")
        exp = self.manifest.get("expected_implemented")
        self.assertIsInstance(exp, list, "expected_implemented — не список")
        self.assertIsInstance(self.manifest.get("baseline"), str,
                              "в манифесте нет строки baseline (нельзя проверить, "
                              "против какого состояния он задан)")
        return list(exp)

    @staticmethod
    def _domain_of(module: str) -> str:
        """``mcpg.tools.<domain>`` -> ``<domain>``; модуль может прийти и без пакета."""
        return module.rsplit(".", 1)[-1] if module else ""

    @staticmethod
    def _module_role(module: str) -> str:
        """Роль модуля из его ``DOMAIN_ROLE`` (``impl`` по умолчанию, ``carrier``)."""
        name = (module or "").rsplit(".", 1)[-1]
        if not name:
            return "impl"
        try:
            mod = importlib.import_module(f"mcpg.tools.{name}")
        except ImportError:
            return "impl"
        return str(getattr(mod, "DOMAIN_ROLE", "impl"))

    def test_s4c_implementation_manifest(self):
        from mcpg.tools.registry import default_registry

        expected = self._expected()
        forbidden = self.manifest.get("forbidden_stub_markers") or ["register_stub"]
        min_bytes = int(self.manifest.get("min_implemented_bytes") or self.DEFAULT_MIN_BYTES)

        reg = default_registry()
        all_domains = sorted({self._domain_of(t.module) for t in reg.all()} - {""})
        # факт реализации считается ПО МОДУЛЮ РЕГИСТРАЦИИ и с учётом роли модуля
        # (``DOMAIN_ROLE``): домен реализован, если он отдал хотя бы один реальный
        # обработчик и сам не объявил ни одной заглушки. Заглушки модуля-«носителя»
        # (``unassigned``: контракты Go-регистраций чужих файлов) о готовности
        # продукта ничего не говорят — их контракты привязаны в своих доменах.
        # Раньше признак был обратный («в модуле домена нет ни одной заглушки»):
        # он краснел на домене, который реализован ЧАСТИЧНО, и молчал о том,
        # что ``alerting`` отдал реализацию, пока ``unassigned`` держит 7 заглушек.
        carrier_modules = {
            self._domain_of(t.module) for t in reg.all()
            if self._module_role(t.module) == "carrier"
        }
        impl_domains = sorted({
            self._domain_of(module)
            for module, st in reg.module_stats().items()
            if st["impl"] > 0 and st["stub"] == 0
            and self._domain_of(module) not in carrier_modules
        } - {""})
        stub_domains = sorted({
            self._domain_of(t.module) for t in reg.all() if t.is_stub
        } - {""})
        print(f"\n  S-4c: implemented {len(impl_domains)}/{len(all_domains)}, "
              f"expected {len(expected)}")

        self.assertEqual(
            sorted(expected), sorted(impl_domains),
            "фактические реализованные домены не совпадают с манифестом: "
            f"лишние (реализованы, но не в манифесте) = "
            f"{sorted(set(impl_domains) - set(expected))}; "
            f"недоделанные (в манифесте, но заглушка/нет) = "
            f"{sorted(set(expected) - set(impl_domains))}")

        if not expected:
            return

        util = os.path.join(self.TOOLS_DIR, "_util.py")
        self.assertTrue(
            os.path.isfile(util),
            "манифест объявляет реализованные домены "
            f"{sorted(expected)}, но общего модуля mcpg/tools/_util.py нет")

        problems = []
        for domain in sorted(expected):
            path = os.path.join(self.TOOLS_DIR, f"{domain}.py")
            if not os.path.isfile(path):
                problems.append(f"{domain}: модуль отсутствует")
                continue
            size = os.path.getsize(path)
            if size < min_bytes:
                problems.append(
                    f"{domain}: {size} Б < порога {min_bytes} Б (каркас, не реализация; "
                    f"домен в группе заглушек: {domain in stub_domains})")
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            hits = [m for m in forbidden if m in text]
            if hits:
                problems.append(f"{domain}: в модуле маркеры заглушки {hits}")
        self.assertEqual(problems, [], "домены из манифеста не реализованы: " + "; ".join(problems))


# --- S4e: маркер пустой схемы (К-10, задание З-2) ----------------------------


class EmptySchemaMarkerTests(unittest.TestCase):
    """S-4e: ``emptySchemaExpected`` — свойство инструмента, база — профиль ``plain``.

    Дефект до правки З-2: ``contract_gen.py`` вычислял маркер по итоговой (dmo)
    схеме, и поле ставилось только при пустой dmo-схеме — то есть **никогда**
    (в dmo у трёх «законно пустых» появляется ``orgId``). Проверки:

      1. поле есть у всех контрактов и имеет явный тип ``bool``;
      2. ``true`` ровно у трёх инструментов (пустых в ``plain``);
      3. ``false`` у остальных — явно, а не «отсутствует»;
      4. пустота подтверждается по самому оракулу ``plain`` (не по списку имён):
         у ``true``-инструментов в ``inputSchema`` нет ``properties``;
      5. маркер не зависит от профиля: у трёх инструментов в dmo-схеме есть
         ``properties`` (orgId), и это не отменяет маркер.
    """

    MANIFEST_SCHEMA = os.path.join(PRODUCT, "mcpg_spec", "snapshot", "contracts_schema.json")
    PLAIN_ORACLE = os.path.join(PRODUCT, "mcpg_spec", "snapshot", "oracle",
                                "tools_oracle_plain.json")
    EXPECTED_TRUE = {
        "user_info",
        "list_provisioning_repositories",
    }

    def test_s4e_marker_on_every_contract(self):
        with open(self.MANIFEST_SCHEMA, encoding="utf-8") as fh:
            contracts = {c["name"]: c for c in json.load(fh)}
        self.assertTrue(contracts, "реестр контрактов пуст")
        missing = sorted(n for n, c in contracts.items() if "emptySchemaExpected" not in c)
        self.assertEqual(missing, [], f"нет маркера emptySchemaExpected: {missing}")
        bad_type = sorted(n for n, c in contracts.items()
                          if not isinstance(c["emptySchemaExpected"], bool))
        self.assertEqual(bad_type, [], f"маркер не bool: {bad_type}")

    def test_s4e_true_exactly_two(self):
        with open(self.MANIFEST_SCHEMA, encoding="utf-8") as fh:
            contracts = {c["name"]: c for c in json.load(fh)}
        true_names = sorted(n for n, c in contracts.items() if c["emptySchemaExpected"] is True)
        false_names = [n for n, c in contracts.items() if c["emptySchemaExpected"] is False]
        self.assertEqual(true_names, sorted(self.EXPECTED_TRUE))
        self.assertEqual(len(false_names), len(contracts) - len(self.EXPECTED_TRUE),
                         "у остальных маркер обязан быть явным false")

    def test_s4e_plain_oracle_is_the_base(self):
        with open(self.PLAIN_ORACLE, encoding="utf-8") as fh:
            plain = {c["name"]: c for c in json.load(fh)}
        with open(self.MANIFEST_SCHEMA, encoding="utf-8") as fh:
            contracts = {c["name"]: c for c in json.load(fh)}
        empty_in_plain = sorted(
            n for n, c in plain.items()
            if not ((c.get("inputSchema") or {}).get("properties") or {}))
        self.assertEqual(empty_in_plain, sorted(self.EXPECTED_TRUE),
                         "набор пустых схем по оракулу plain разошёлся со списком")
        for name in self.EXPECTED_TRUE:
            self.assertTrue(contracts[name]["emptySchemaExpected"], name)
            # в снапшоте (dmo) схема НЕ пустая — маркер всё равно true
            self.assertTrue(contracts[name]["inputSchema"].get("properties"), name)
            self.assertIn("orgId", contracts[name]["inputSchema"]["properties"], name)

    def test_s4e_registry_exposes_marker(self):
        """Реестр читает маркер в контракт (``contract.empty_schema_expected``)."""
        from mcpg.tools.registry import default_registry

        reg = default_registry()
        flagged = sorted(t.name for t in reg.all() if t.contract.empty_schema_expected)
        self.assertEqual(flagged, sorted(self.EXPECTED_TRUE))

# --- S4i: валидация содержимого варианта профиля (задание З-3б) --------------


class ProfileVariantValidationTests(unittest.TestCase):
    """S-4i: ``load_contracts`` не применяет испорченный вариант молча.

    До правки З-3б ``_profile_contract`` брал ``annotations`` варианта как есть:
    вариант без ``description`` подменял текст канонического объявления, а
    ``annotations`` не-объект превращался в пустой словарь. Мутации — на копии
    контрактов в памяти (файлы не правятся); каждый дефект обязан дать
    ``SpecError`` с именем инструмента и профилем.
    """

    MUTATIONS = {
        "annotations не объект": lambda e: e.__setitem__("annotations", "read"),
        "annotations испорчен (без readOnlyHint)": lambda e: e.__setitem__(
            "annotations", {"hints": []}),
        "нет description": lambda e: e.pop("description"),
        "пустой description": lambda e: e.__setitem__("description", ""),
        "нет inputSchema": lambda e: e.pop("inputSchema", None),
        "access вне read|write": lambda e: e.__setitem__("access", "rw"),
    }

    @staticmethod
    def _pairs(contracts):
        return [(c, prof, entry) for c in contracts
                for prof, entry in (c.profile_variants or {}).items()
                if isinstance(entry, dict)]

    def test_s4i_real_variants_are_valid(self):
        """Зелёный: все варианты на диске проходят проверку и применяются целиком."""
        from copy import deepcopy

        from mcpg_spec import loader

        # Своя копия объектов: тест не должен ни зависеть, ни влиять на кэш класса
        pairs = self._pairs(deepcopy(loader._load_canonical("auto")))
        self.assertTrue(pairs, "в снапшоте нет профильных вариантов — тест ничего не мерил")
        for c, prof, entry in pairs:
            loader._validate_variant(c.name, prof, entry)  # не бросает
            applied = loader._profile_contract(c, prof)
            self.assertEqual(applied.description, entry["description"])
            self.assertEqual(applied.annotations, entry["annotations"])

    def test_s4i_broken_variant_raises(self):
        """Красный: каждая мутация варианта → SpecError (до правки проходила молча)."""
        from copy import deepcopy

        from mcpg_spec import loader

        pairs = self._pairs(loader._load_canonical("auto"))
        self.assertTrue(pairs)
        sample = deepcopy(pairs[:1]) + deepcopy(pairs[-1:])
        checked = 0
        for mutation_name, mutate in self.MUTATIONS.items():
            for c, prof, entry in deepcopy(sample):
                mutate(entry)
                with self.assertRaises(loader.SpecError, msg=mutation_name) as ctx:
                    loader._profile_contract(c, prof)
                self.assertIn(c.name, str(ctx.exception))
                self.assertIn(prof, str(ctx.exception))
                checked += 1
        self.assertEqual(checked, 2 * len(self.MUTATIONS))

    def test_s4i_broken_variant_blocks_load_contracts(self):
        """Сквозной путь: битый вариант в источнике → ``load_contracts`` падает."""
        from mcpg_spec import loader

        from copy import deepcopy

        target, prof, _entry = self._pairs(loader._load_canonical("auto"))[0]
        broken = deepcopy(loader._load_canonical("auto"))  # копия: файлы и кэш не правим
        for c in broken:
            if c.name == target.name:
                c.profile_variants[prof] = dict(c.profile_variants[prof], description="")
        saved = dict(loader._CACHE)
        try:
            loader._CACHE.clear()          # load_contracts читает кэш источника
            loader._CACHE["auto"] = broken
            with self.assertRaises(loader.SpecError):
                loader.load_contracts("auto", profile=prof)
        finally:
            loader._CACHE.clear()
            loader._CACHE.update(saved)


# --- S4d: guard перезаписи реализованных модулей (задание З-1) ---------------


class OverwriteGuardTests(unittest.TestCase):
    """S-4d: ``gen_tools.generate`` ОТКАЗЫВАЕТ, если модуль домена не каркас.

    Инцидент 2026-10-20 15:34:14: stage 3 конвейера вызвал генератор, тот молча
    перезаписал 36 реализованных модулей каркасом (``continue``/тихая запись) —
    реализация ушла без единого отказа. Guard З-1 обязан **отказать** прогону:
    исключение ``ImplementedOverwriteRefused``, ненулевой код, на диске — ни байта.

    Тест изолирован: ``generate(..., tools_dir=<временный каталог>)`` — боевой
    ``mcpg/tools`` не затрагивается ни при каком исходе.

    РЕД. 2026-10-21 (задание Версты п.2, инцидент И-2): тест
    ``test_s4d_force_flag_allows_implemented_overwrite`` раньше вызывал
    ``generate(..., force_overwrite_implemented=True, tools_dir=self.tmp)``, где
    ``self.tmp`` — ПУСТОЙ каталог, поэтому модули писались туда. Но ``generate``
    дополнительно делает ``snapshot_inputs()`` — он перезаписывает РЕАЛЬНЫЙ
    снимок контрактов ``mcpg_spec/snapshot/`` в боевом дереве; кроме того,
    ``test_s4d_stub_module_overwrite_ALLOWED`` проходил по боевому ``sql.py``.
    Теперь каждая запись уходит в песочницу: ``mcpg_spec.loader.SNAPSHOT_DIR``
    подменяется на временный каталог и восстанавливается в ``tearDown``; тесты,
    пишущие реализованный модуль без флага, дополнительно доказывают, что
    боевой ``sql.py`` не изменился (md5).
    """

    TOOLS_DIR = os.path.join(PRODUCT, "mcpg", "tools")
    # признаки каркаса — по постановке З-1 (и манифесту expected_implemented.json)
    STUB_MARKER = "register_stub"
    IMPL_MIN_BYTES = 2500
    # модуль, присутствующий в контрактах SDD (берётся из живого SDD, не выдумывается)
    PROBE_MODULE = "sql"

    def setUp(self):
        import tempfile

        import mcpg_spec.loader as _loader

        # ``SNAPSHOT_DIR`` в loader — относительный путь (`os.path.join(_HERE, …)`);
        # подменять его на абсолютный временный каталог, иначе после смены cwd
        # (запуск из другого каталога) песочница указывает в никуда.
        real_snapshot = os.path.abspath(_loader.SNAPSHOT_DIR)
        if not os.path.isfile(os.path.join(real_snapshot, "contracts_schema.json")):
            # запуск из чужого cwd: путь loader'а относительный — берём его от файла
            real_snapshot = os.path.join(PRODUCT, "mcpg_spec", "snapshot")
        self.snapshot_real = _loader.SNAPSHOT_DIR
        self._tmp = tempfile.TemporaryDirectory(prefix="s4d_guard_")
        self.tmp = self._tmp.name
        # --- песочница снимка контрактов (см. ред. 2026-10-21 в докстроке) ---
        self.snapshot_sandbox = os.path.join(self.tmp, "_snapshot_sandbox")
        os.makedirs(self.snapshot_sandbox, exist_ok=True)
        # loader ищет живые контракты во внешнем источнике (MCPG_SPEC_SOURCE_DIR);
        # в изолированном дереве (мутационный прогон) их может не быть — фиксируем
        # поиск на снимке песочницы
        live_ok = bool(_loader.SOURCE_DIR) and os.path.isfile(os.path.join(
            _loader.SOURCE_DIR, _loader.REL_SCHEMA))
        self._saved_resolve = _loader._resolve_source
        if not live_ok:
            def _snapshot_only(source: str):
                snap = self.snapshot_sandbox
                return (os.path.join(snap, "contracts_schema.json"),
                        os.path.join(snap, "tools_registry.csv"),
                        os.path.join(snap, "layers_map.csv"), "snapshot")

            _loader._resolve_source = _snapshot_only
        for fn in ("contracts_schema.json", "tools_registry.csv", "layers_map.csv"):
            src = os.path.join(real_snapshot, fn)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(self.snapshot_sandbox, fn))
        _loader.SNAPSHOT_DIR = self.snapshot_sandbox
        _loader._CACHE.clear()   # кэш контрактов не должен нести путь прошлой песочницы
        # боевой модуль-зонд: снимок состояния до теста
        self.battle_probe = os.path.join(self.TOOLS_DIR, f"{self.PROBE_MODULE}.py")
        self.battle_md5 = (self._md5(self.battle_probe)
                           if os.path.isfile(self.battle_probe) else None)
        # S-4d / M-GT-1: состав каталогов «до теста» — проверка «ничего не появилось
        # вне песочницы» (см. ``_assert_snapshot_confined``)
        self.battle_ls = {folder: set(os.listdir(folder))
                          for folder in (PRODUCT, self.TOOLS_DIR)
                          if os.path.isdir(folder)}

    def tearDown(self):
        import mcpg_spec.loader as _loader

        _loader.SNAPSHOT_DIR = self.snapshot_real
        _loader._resolve_source = self._saved_resolve
        _loader._CACHE.clear()
        # инвариант изоляции: боевой каталог не изменился за время теста
        now = (self._md5(self.battle_probe)
               if os.path.isfile(self.battle_probe) else None)
        self._tmp.cleanup()
        if now != self.battle_md5:
            raise AssertionError(
                f"S-4d: тест изменил боевой {self.PROBE_MODULE}.py "
                f"({self.battle_md5} -> {now}) — изоляция нарушена")

    # --- вспомогательные -------------------------------------------------
    @staticmethod
    def _md5(path: str) -> str:
        import hashlib

        with open(path, "rb") as fh:
            return hashlib.md5(fh.read()).hexdigest()

    def _gen(self):
        sys.path.insert(0, _HERE)
        try:
            import gen_tools
        finally:
            if sys.path and sys.path[0] == _HERE:
                sys.path.pop(0)
        return gen_tools

    def _write_implemented(self) -> str:
        """«Реализованный» модуль: нет ``register_stub``, размер ≥ порога (≥ 2500 Б).

        Признаки каркаса берутся из констант теста, а не из ``gen_tools``: иначе на
        коде без guard тесты падали бы ``AttributeError`` — «случайный красный»,
        который доказывает отсутствие константы, но не отсутствие защиты.
        """
        gen_tools = self._gen()
        path = os.path.join(self.tmp, f"{self.PROBE_MODULE}.py")
        body = [
            '"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py.\n',
            "\nМодуль домена {m} (реализация В1-6).\n\"\"\"\n".format(m=self.PROBE_MODULE),
            "from __future__ import annotations\n\n",
            "from .registry import ToolRegistry\n\n",
            f"MODULE = {self.PROBE_MODULE!r}\n",
            "HANDLERS = {}\n\n",
            "def register(registry: ToolRegistry, module_name: str = __name__) -> None:\n",
            "    for contract in registry.contracts_of_module(MODULE):\n",
            "        registry.register_from_spec(\n",
            "            contract.name, lambda args, ctx: {'ok': True}, module_name)\n\n",
            "# --- маркерная прокладка реализации (доводит размер до порога) ---\n",
        ]
        body.extend(f"# реализация {i:04d}: обработчик домена {self.PROBE_MODULE}\n"
                    for i in range(60))
        text = "".join(body)
        self.assertNotIn(self.STUB_MARKER, text, "фикстура не должна содержать маркер каркаса")
        self.assertGreaterEqual(len(text.encode("utf-8")), self.IMPL_MIN_BYTES,
                                "фикстура «реализации» обязана быть не меньше порога")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def _write_stub(self) -> str:
        """Каркас: маркер ``register_stub`` + размер < порога."""
        path = os.path.join(self.tmp, f"{self.PROBE_MODULE}.py")
        text = (
            '"""СГЕНЕРИРОВАНО: не редактировать вручную — см. scripts/gen_tools.py."""\n'
            "from __future__ import annotations\n\n"
            "from .registry import ToolRegistry\n\n"
            f"MODULE = {self.PROBE_MODULE!r}\n\n\n"
            "def register(registry: ToolRegistry, module_name: str = __name__) -> None:\n"
            "    for contract in registry.contracts_of_module(MODULE):\n"
            "        registry.register_stub(contract.name, module_name)\n"
        )
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.assertIn(self.STUB_MARKER, text)
        self.assertLess(len(text.encode("utf-8")), self.IMPL_MIN_BYTES)
        return path

    # --- тесты ------------------------------------------------------------
    def test_s4d_implemented_module_overwrite_REFUSED(self):
        """Реализованный модуль: генератор отказывает, файл НЕ перезаписан (md5 до==после).

        Падает на коде без guard: там ``generate`` молча вернёт словарь, модуль будет
        перезаписан каркасом, md5 изменится — и ``assertRaises`` не сработает.
        """
        gen_tools = self._gen()
        path = self._write_implemented()
        md5_before = self._md5(path)
        size_before = os.path.getsize(path)

        refused_cls = getattr(gen_tools, "ImplementedOverwriteRefused", None)
        self.assertIsNotNone(
            refused_cls,
            "gen_tools не объявляет ImplementedOverwriteRefused — guard З-1 отсутствует")
        with self.assertRaises(refused_cls) as ctx:
            # tools_dir передаётся как keyword: на старом коде это TypeError,
            # который assertRaises НЕ глотает (ожидается только refused_cls)
            gen_tools.generate(check_only=False, tools_dir=self.tmp)
        msg = str(ctx.exception)
        self.assertIn(f"модуль {self.PROBE_MODULE} реализован", msg)
        self.assertIn("перезапись запрещена", msg)
        self.assertIn(f"{size_before} Б", msg)

        self.assertTrue(os.path.exists(path), "файл исчез — недопустимо")
        self.assertEqual(self._md5(path), md5_before, "файл перезаписан — guard не сработал")
        self.assertEqual(os.path.getsize(path), size_before)

    def test_s4d_check_only_also_refused(self):
        """``--check`` тоже отказывает: «холостой» прогон не должен маскировать риск."""
        gen_tools = self._gen()
        path = self._write_implemented()
        md5_before = self._md5(path)
        refused_cls = getattr(gen_tools, "ImplementedOverwriteRefused", None)
        self.assertIsNotNone(refused_cls, "guard З-1 отсутствует в gen_tools")
        with self.assertRaises(refused_cls):
            gen_tools.generate(check_only=True, tools_dir=self.tmp)
        self.assertEqual(self._md5(path), md5_before)

    def test_s4d_stub_module_overwrite_ALLOWED(self):
        """Каркасный модуль: перезапись разрешена (регенерация каркаса — штатная работа).

        Ред. 2026-10-21: каркас кладётся в песочницу ``self.tmp`` и там же
        регенерируется — боевой ``mcpg/tools/<модуль>.py`` (в текущем составе —
        реализованный ``sql.py``) не открывается на запись. Изоляция
        контролируется ``tearDown`` (md5 боевого файла до/после).
        """
        gen_tools = self._gen()
        path = self._write_stub()
        md5_before = self._md5(path)
        res = gen_tools.generate(check_only=False, tools_dir=self.tmp)
        self.assertEqual(res["stale_removed"], [])
        # S-4d / M-GT-1 (ред. 3, 2026-10-21): снимок обязан уйти В песочницу и ни
        # одного байта — за её пределы. Прежняя редакция проверяла только
        # «SNAPSHOT_DIR изменился» на одном тесте (с флагом) — мутант
        # «фиксированный каталог снимка» проходил незамеченным.
        self._assert_snapshot_confined(gen_tools)
        self.assertIn(path, res["changed"], "каркас должен был перечитаться генератором")
        self.assertNotEqual(self._md5(path), md5_before, "каркас не перезаписан")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(self.STUB_MARKER, text)
        self.assertIn("СГЕНЕРИРОВАНО", text)

    def test_s4d_force_flag_allows_implemented_overwrite(self):
        """``--force-overwrite-implemented`` — единственный осознанный путь перезаписи.

        Ред. 2026-10-21: помимо ``tools_dir=self.tmp`` проверяется, что
        осознанная перезапись не выходит за песочницу — снимок контрактов
        пишется в ``snapshot_sandbox`` (см. ``setUp``), боевой ``sql.py`` цел.
        """
        gen_tools = self._gen()
        path = self._write_implemented()
        md5_before = self._md5(path)
        res = gen_tools.generate(check_only=False, force_overwrite_implemented=True,
                                 tools_dir=self.tmp)
        self.assertNotEqual(self._md5(path), md5_before,
                            "с флагом перезапись обязана произойти")
        self.assertIn(path, res["changed"])
        # снимок контрактов ушёл в песочницу, а не в боевой mcpg_spec/snapshot/
        import mcpg_spec.loader as _loader

        self.assertEqual(_loader.SNAPSHOT_DIR, self.snapshot_sandbox,
                         "S-4d: запись снимка вышла за песочницу")
        self._assert_snapshot_confined(gen_tools)

    def _assert_snapshot_confined(self, gen_tools) -> None:
        """S-4d / M-GT-1: все пути снимка, к которым обращался генератор, — в песочнице.

        Дефект, который закрывает проверка (замер 21.10): прежняя редакция
        допускала мутант, у которого снимок пишется в каталог, вычисленный в
        обход подмены ``SNAPSHOT_DIR`` (``PRODUCT/snapshot_battle``) — тест
        оставался зелёным, а боевой каталог продукта менялся. Доказательство:
        (а) модульная константа генератора совпадает с песочницей теста;
        (б) в песочнице снимка действительно есть ``contracts_schema.json``
        (запись состоялась и была направлена туда);
        (в) в каталоге продукта не появилось ни одного файла снимка, которого там
        не было до теста (снимок состояния родительского каталога продукта).
        """
        import mcpg_spec.loader as _loader

        # (а) проверяем ФАКТИЧЕСКИЕ пути записи, а не модульную константу: сама по себе
        # константа — легальное значение по умолчанию, но если запись идёт по ней, то
        # снимок в песочнице не появится (проверка (б)) или появится вне её ((в)).
        written = [p for p in (getattr(gen_tools, "_last_snapshot_paths", None) or [])]
        for path in written:
            self.assertTrue(
                os.path.abspath(path).startswith(os.path.abspath(self.tmp) + os.sep),
                f"S-4d: снимок записан вне песочницы теста: {path}")
        self.assertTrue(
            os.path.isfile(os.path.join(self.snapshot_sandbox, "contracts_schema.json")),
            "S-4d: снимок контрактов не записан в песочницу (путь снимка не следует "
            f"за подменой SNAPSHOT_DIR; модульная константа = "
            f"{getattr(gen_tools, 'SNAPSHOT', None)!r})")
        self.assertEqual(
            os.path.abspath(str(_loader.SNAPSHOT_DIR)),
            os.path.abspath(self.snapshot_sandbox),
            "S-4d: loader.SNAPSHOT_DIR сменился за время теста")
        for folder in (PRODUCT, self.TOOLS_DIR):
            now = set(os.listdir(folder))
            self.assertLessEqual(
                now, self.battle_ls.get(folder, set()),
                f"S-4d: в каталоге продукта появились файлы вне песочницы: "
                f"{sorted(now - self.battle_ls.get(folder, set()))}")

    def test_s4d_cli_returns_nonzero_and_text(self):
        """CLI-путь: rc≠0 («отказ: модуль <name> реализован …»), файл не изменён.

        Проверяется на КОПИИ боевого каталога: ``TOOLS_DIR`` генератора подменяется
        на временную папку внутри теста (боевые модули не открываются на запись).
        """
        gen_tools = self._gen()
        path = self._write_implemented()
        md5_before = self._md5(path)
        saved = gen_tools.TOOLS_DIR
        gen_tools.TOOLS_DIR = self.tmp
        try:
            err = io.StringIO()
            old = sys.stderr
            sys.stderr = err
            try:
                rc = gen_tools.main([])
            finally:
                sys.stderr = old
        finally:
            gen_tools.TOOLS_DIR = saved
        self.assertNotEqual(rc, 0, "CLI обязан вернуть ненулевой код при отказе guard")
        self.assertIn(f"модуль {self.PROBE_MODULE} реализован", err.getvalue())
        self.assertEqual(self._md5(path), md5_before)


# --- S4f: живой прогон реализаций домена sql (задание З-2) --------------------


class SqlDomainTests(unittest.TestCase):
    """S-4f: реализация домена ``sql`` (4 инструмента) работает по SDD, без сети.

    Сеть подменена ``mcpg.testing.mocks.FakeOpener`` (запись запросов + ответ по
    URL). Проверяется не «модуль на месте», а **поведение**:

      * ``query_sql``: путь ``/api/ds/query``, тело (datasource/rawSql/refId/format,
        ``from``/``to`` в миллисекундах), макрос ``$__timeFilter`` диалекта,
        ``LIMIT`` по умолчанию, разбор кадров SDK → ``columns``/``rows``/
        ``rowCount``; ``hints`` при пустом ответе;
      * ``list_sql_tables``/``list_sql_databases``: SQL диалекта и серверный
        лимит ``LIMIT 500``; ``list_sql_databases`` (Athena) — ``POST /resources``;
      * ``describe_sql_table`` (Athena) — ``POST .../resources/columns`` с телом
        ``{table, ...}``;
      * org: заголовок ``X-Grafana-Org-Id`` ставится из аргумента ``orgId``;
      * ошибки: 404 datasource → «not found», HTTP 500 → ``BackendError`` с
        текстом Go (``query returned status 500``), неподдерживаемый тип →
        перечень поддерживаемых типов.

    Тест красный без реализации: при каркасе домена обработчики — заглушки,
    ``ToolNotImplementedError`` на первом же вызове (доказано в отчёте З-2 §6).
    """

    @staticmethod
    def _ds(uid: str, ds_type: str):
        from mcpg.clients.transport import HttpResponse

        body = json.dumps({"uid": uid, "type": ds_type, "name": uid, "jsonData": {}})
        return HttpResponse(200, {}, body.encode(), f"/api/datasources/uid/{uid}")

    @staticmethod
    def _frames(cols, rows):
        return {
            "results": {
                "A": {
                    "status": 200,
                    "frames": [{
                        "schema": {"fields": [{"name": c} for c in cols]},
                        "data": {"values": [[r[i] for r in rows] for i in range(len(cols))]},
                    }],
                }
            }
        }

    def _ctx(self, responder):
        from mcpg.clients.transport import HttpTransport
        from mcpg.core.config import Config
        from mcpg.core.context import ToolContext
        from mcpg.testing.mocks import FakeOpener

        cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=1,
                     dynamic_multi_org=True)
        opener = FakeOpener(responder)
        transport = HttpTransport(cfg, opener=opener)
        ctx = ToolContext(cfg=cfg, org_id=0)

        class _Client:
            def api_request(self, method, path, *, params=None, body=None, org=None,
                            extra_headers=None):
                return transport.request(method, path, params=params, json_body=body,
                                         org=org, raise_for_status=False)

        ctx.grafana = lambda: _Client()  # type: ignore[assignment]
        return ctx, opener

    def _call(self, name: str, payload: dict, ctx):
        from mcpg.tools.registry import default_registry

        reg = default_registry()
        contract = reg.get(name).contract
        args = dict(payload, **{"__tool__": name, "__contract__": contract})
        return reg.get(name).handler(args, ctx)

    def test_s4f_sql_query_path_payload_and_rows(self):
        from mcpg.clients.transport import HttpResponse

        captured = {}

        def responder(req):
            if "/api/ds/query" in req.url:
                captured["body"] = json.loads(req.body.decode())
                return HttpResponse(200, {}, json.dumps(
                    self._frames(["n"], [[1], [2]])).encode(), req.url)
            return self._ds("pg1", "grafana-postgresql-datasource")

        ctx, opener = self._ctx(responder)
        res = self._call("query_sql", {
            "datasourceUid": "pg1", "orgId": 7,
            "query": "SELECT n FROM t WHERE $__timeFilter(ts)",
            "start": "1000000000000", "end": "1000003600000"}, ctx)
        body = captured["body"]
        query = body["queries"][0]
        self.assertEqual(query["datasource"],
                         {"uid": "pg1", "type": "grafana-postgresql-datasource"})
        self.assertEqual((query["refId"], query["format"]), ("A", "table"))
        self.assertEqual((body["from"], body["to"]), ("1000000000000", "1000003600000"))
        self.assertIn("ts BETWEEN '2001-09-09 01:46:40' AND '2001-09-09 02:46:40'",
                      query["rawSql"])
        self.assertTrue(query["rawSql"].endswith("LIMIT 100"))
        self.assertEqual(res.payload["rowCount"], 2)
        self.assertEqual(res.payload["columns"], ["n"])
        self.assertEqual(opener.requests[0].headers.get("X-Grafana-Org-Id"), "7")
        mcp = res.to_mcp()
        self.assertFalse(mcp["isError"])
        self.assertEqual(json.loads(mcp["content"][0]["text"])["rowCount"], 2)

    def test_s4f_sql_hints_on_empty_result(self):
        from mcpg.clients.transport import HttpResponse

        def responder(req):
            if "/api/ds/query" in req.url:
                return HttpResponse(200, {}, json.dumps(self._frames(["x"], [])).encode(), req.url)
            return self._ds("ch1", "grafana-clickhouse-datasource")

        ctx, _ = self._ctx(responder)
        res = self._call("query_sql", {"datasourceUid": "ch1", "query": "SELECT 1"}, ctx)
        hints = res.payload.get("hints") or {}
        self.assertEqual(hints.get("summary"),
                         "The ClickHouse query returned no rows for the specified parameters.")
        self.assertTrue(hints.get("possibleCauses"))
        self.assertIn("timeRange", hints.get("debug") or {})

    def test_s4f_sql_list_tables_and_databases(self):
        from mcpg.clients.transport import HttpResponse

        seen = []

        def responder(req):
            if "/api/ds/query" in req.url:
                raw = json.loads(req.body.decode())["queries"][0]["rawSql"]
                seen.append(raw)
                if "INFORMATION_SCHEMA.SCHEMATA" in raw:
                    return HttpResponse(200, {}, json.dumps(
                        self._frames(["SCHEMA_NAME"], [["app"]])).encode(), req.url)
                return HttpResponse(200, {}, json.dumps(self._frames(
                    ["TABLE_SCHEMA", "TABLE_NAME", "TABLE_TYPE"],
                    [["app", "orders", "BASE TABLE"]])).encode(), req.url)
            return self._ds("my1", "mysql")

        ctx, _ = self._ctx(responder)
        tables = self._call("list_sql_tables", {"datasourceUid": "my1"}, ctx)
        dbs = self._call("list_sql_databases", {"datasourceUid": "my1"}, ctx)
        self.assertEqual(tables.payload["tables"],
                         [{"database": "app", "name": "orders", "type": "BASE TABLE"}])
        self.assertEqual(dbs.payload["databases"], [{"database": "app"}])
        # серверный лимит — только у list_sql_tables (list_databases диалекты
        # перечисляют целиком; так и в Go-версии)
        self.assertTrue(seen[0].endswith("LIMIT 500"), seen)
        self.assertNotIn("LIMIT", seen[1], seen)

    def test_s4f_sql_athena_resources(self):
        from mcpg.clients.transport import HttpResponse

        captured = {}

        def responder(req):
            if req.method == "POST":
                captured["url"] = req.url
                captured["body"] = json.loads(req.body.decode())
                return HttpResponse(200, {}, b'["id","name"]', req.url)
            return self._ds("at1", "grafana-athena-datasource")

        ctx, _ = self._ctx(responder)
        res = self._call("describe_sql_table",
                         {"datasourceUid": "at1", "table": "events", "database": "db1"}, ctx)
        self.assertTrue(captured["url"].endswith("/api/datasources/uid/at1/resources/columns"))
        self.assertEqual(captured["body"], {"table": "events", "database": "db1"})
        self.assertEqual(res.payload["columns"], [{"name": "id"}, {"name": "name"}])

    def test_s4f_sql_errors(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.core.errors import BackendError
        from mcpg.tools._util import ToolError

        ctx, _ = self._ctx(lambda req: HttpResponse(404, {}, b'{"message":"nf"}', req.url))
        with self.assertRaises(ToolError) as exc:
            self._call("query_sql", {"datasourceUid": "nope", "query": "SELECT 1"}, ctx)
        self.assertIn("not found", str(exc.exception))

        def responder_500(req):
            if "/api/ds/query" in req.url:
                return HttpResponse(500, {}, b'{"message":"boom"}', req.url)
            return self._ds("pg1", "grafana-postgresql-datasource")

        ctx, _ = self._ctx(responder_500)
        with self.assertRaises(BackendError) as exc2:
            self._call("query_sql", {"datasourceUid": "pg1", "query": "SELECT 1"}, ctx)
        self.assertEqual(exc2.exception.status, 500)
        self.assertIn("query returned status 500", str(exc2.exception))

        ctx, _ = self._ctx(lambda req: self._ds("rd1", "redis-datasource"))
        with self.assertRaises(ToolError) as exc3:
            self._call("query_sql", {"datasourceUid": "rd1", "query": "SELECT 1"}, ctx)
        self.assertIn("unsupported SQL datasource type", str(exc3.exception))


# --- S4g: общая обёртка _util (предметные тесты) ------------------------------


class UtilUnitTests(unittest.TestCase):
    """S-4g: ``mcpg/tools/_util.py`` проверяется НАПРЯМУЮ, а не только через домен.

    Основание — замечание Версты к пакету 1: обёртку используют все 36 доменов,
    ошибка в ней размножается по всему порту. Проверяется:

      * ``register_impls``: привязка по ``contract.go_handler`` (без литералов имен
        инструментов), отсутствующий обработчик → ``register_stub``,
        «лишний» обработчик → ``ToolError``;
      * ``grafana_request``: заголовок ``X-Grafana-Org-Id`` из ``orgId``,
        ``accept_status`` возвращает ответ как есть, статус ≥400 без
        ``accept_status`` → ``BackendError`` с текстом ``<what> returned status``;
      * ``backend_error``: код статуса, усечение тела, метод/URL в ``detail``;
      * ``paginate``: остановка на короткой/пустой странице, потолок ``max_pages``,
        нормализация ``limit`` по ``min_limit``/``max_limit``;
      * ``truncate_list``: срез и сохранение порядка;
      * ``fill_datasource_defaults``: catalog/database/defaultDatabase/region,
        неприкосновенность уже заданных значений;
      * ``parse_rfc3339``/``relative_shift``: Z/смещение/наносекунды, ``now``,
        ``now-1h``, ``now+30m``, отказы (``None``) на мусоре и неизвестных единицах;
      * ``ToolResult.to_mcp``: конверт ``content[0].text`` + ``isError=False``.
    """

    @staticmethod
    def _ctx(responder, *, org_id: int = 0):
        from mcpg.clients.transport import HttpTransport
        from mcpg.core.config import Config
        from mcpg.core.context import ToolContext
        from mcpg.testing.mocks import FakeOpener

        cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=3,
                     dynamic_multi_org=True)
        opener = FakeOpener(responder)
        transport = HttpTransport(cfg, opener=opener)
        ctx = ToolContext(cfg=cfg, org_id=org_id)

        class _Client:
            def api_request(self, method, path, *, params=None, body=None, org=None,
                            extra_headers=None):
                return transport.request(method, path, params=params, json_body=body,
                                         org=org, raise_for_status=False)

        ctx.grafana = lambda: _Client()  # type: ignore[assignment]
        return ctx, opener

    def test_s4g_register_impls_binds_by_handler_and_stubs_missing(self):
        from mcpg.tools import _util

        calls = []

        class _Reg:
            # профиль-подмножества (З-3е, F-1) — часть контракта реестра для
            # register_impls: канон обязан падать на обработчике без контракта
            profile = "dmo"

            def is_subset_profile(self):
                return False

            def note_skip(self, module, handler_key, func=None):
                calls.append(("skip", handler_key, None))

            def contracts_of_module(self, module):
                class _C:
                    module = "dom"

                    def __init__(self, name, handler):
                        self.name = name
                        self.go_handler = handler

                return [_C("tool_a", "handlerA"), _C("tool_b", "handlerB")]

            def register_from_spec(self, name, func, module, implemented=None):
                calls.append(("impl", name, implemented))

            def names(self):
                # имя контракта чужим модулем не занято: двойник описывает один домен
                return []

            def contracts(self):
                # пустой набор SDD: полного индексного поиска не будет, «noSuch»
                # останется обработчиком без контракта (канон обязан падать)
                return []

            def find(self, name):
                return None

            def register_stub(self, name, module=""):
                calls.append(("stub", name, None))

        def handler_a(args, ctx):
            return {"ok": True}

        bound = _util.register_impls(_Reg(), "dom", {"handlerA": handler_a})
        self.assertEqual([b.name for b in bound], ["tool_a"])
        self.assertEqual(calls, [("impl", "tool_a", True), ("stub", "tool_b", None)],
                         "реализация привязана не по go_handler или пропущен стаб")

        with self.assertRaises(_util.ToolError) as exc:
            _util.register_impls(_Reg(), "dom", {"handlerA": handler_a, "noSuch": handler_a})
        self.assertIn("реализации без контракта", str(exc.exception))

    def test_s4g_grafana_request_org_header_and_errors(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.core.errors import BackendError
        from mcpg.tools import _util

        seen = {}

        def responder(req):
            seen["org"] = req.headers.get("X-Grafana-Org-Id")
            seen["path"] = req.url
            return HttpResponse(200, {}, b'{"ok":true}', req.url)

        ctx, _ = self._ctx(responder)
        resp = _util.grafana_request(ctx, "GET", "/api/teams/search", args={"orgId": 42})
        self.assertEqual(resp.status, 200)
        self.assertEqual(seen["org"], "42", "org-заголовок не взят из аргумента orgId")
        self.assertIn("/api/teams/search", seen["path"])

        # ошибка бэкенда: статус ≥400 → BackendError с текстом Go и кодом
        ctx, _ = self._ctx(lambda req: HttpResponse(503, {}, b'{"message":"down"}', req.url))
        with self.assertRaises(BackendError) as exc2:
            _util.grafana_request(ctx, "GET", "/api/teams/search", what="search teams")
        self.assertEqual(exc2.exception.status, 503)
        self.assertIn("search teams returned status 503", str(exc2.exception))
        self.assertIn("down", str(exc2.exception))

        # accept_status: статус возвращается как есть, без исключения
        ctx, _ = self._ctx(lambda req: HttpResponse(404, {}, b'{"message":"nf"}', req.url))
        resp404 = _util.grafana_request(ctx, "GET", "/api/x", accept_status=(404,))
        self.assertEqual(resp404.status, 404)

    def test_s4g_backend_error_truncates_body(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools import _util

        resp = HttpResponse(500, {}, b"x" * 5000, "/api/ds/query")
        err = _util.backend_error(resp, what="query")
        self.assertEqual(err.status, 500)
        self.assertTrue(str(err).startswith("query returned status 500: "))
        self.assertEqual(len(str(err).split(": ", 1)[1]), 1024, "тело не усечено до 1024 Б")
        self.assertEqual(err.detail.get("url"), "/api/ds/query")

    def test_s4g_paginate_and_truncate(self):
        """S-4g: ``paginate`` — сбор страницами + нормализация ``limit`` по потолкам.

        Семантика (см. докстроку ``_util.paginate``): ``limit`` — размер страницы;
        сбор идёт до короткой/пустой страницы или потолка ``max_pages``; итог режется
        нормализованным ``limit`` (``clamp(limit, min_limit, max_limit)``).

        Ред. 2026-10-20 (пакет 2 З-2): строки ``got == [1..6]`` при ``limit=2`` и
        ``len(...)`` по потолку ``max_pages`` при ``limit=1`` противоречили друг другу — обе опирались
        на «одна страница на вызов», значит и первая должна была дать ``[1, 2]``.
        Первая строка приведена к ``[1, 2]``; потолок ``max_pages`` проверяется
        на монотонном фиде (``endless``). Реализацию под тест не подгоняли.
        """
        from mcpg.tools import _util

        pages = {1: [1, 2], 2: [3, 4], 3: [5, 6]}
        asked = []

        def fetch(page, size):
            asked.append((page, size))
            return pages.get(page, [])

        self.assertEqual(_util.paginate(fetch, limit=2), [1, 2])
        # обход в Go идёт до короткой/пустой страницы (pages 1..3 + пустая 4-я),
        # а не до заполнения выдачи; итог режется уже ПОСЛЕ обхода
        self.assertEqual(len(asked), 4, "обход прекращён раньше пустой страницы")
        self.assertEqual(asked[-1], (4, 2), "обход не дошёл до пустой страницы")
        # сервер отдаёт 1000 независимо от запрошенной страницы (игнорирует limit):
        # limit=9999 нормализуется по max_limit=1000, лишнее — не берём
        self.assertEqual(_util.paginate(lambda p, s: list(range(1, 1001)), limit=9999),
                         list(range(1, 1001)), "limit не обрезан по max_limit=1000")
        # потолок max_pages: сервер отдаёт РОВНО запрошенную страницу (данные не кончаются)
        asked1 = []

        def endless(page, size):
            asked1.append((page, size))
            return list(range(1, size + 1))

        self.assertEqual(len(_util.paginate(endless, limit=1)), 1)  # одна страница = limit
        self.assertEqual(asked1, [(p, 1) for p in range(1, 21)],
                         "потолок max_pages не сработал")
        self.assertEqual(
            _util.paginate(lambda p, s: list(range(1, s * 2 + 1)), limit=2, max_limit=3),
            [1, 2], "limit обрезает выдачу, даже если сервер отдал больше")
        self.assertEqual(_util.paginate(lambda p, s: [s], limit=0), [1],
                         "limit не нормализован по min_limit")
        self.assertEqual(_util.paginate(lambda p, s: [p], limit=0), [1])
        self.assertEqual(_util.truncate_list([3, 1, 2], 2), [3, 1])
        self.assertEqual(_util.truncate_list((4, 5), 0), [4, 5])

    def test_s4g_fill_datasource_defaults(self):
        from mcpg.tools import _util

        ds = {"database": "main", "jsonData": {"catalog": "cat1", "defaultRegion": "eu-west-1",
                                              "defaultDatabase": "ignored"}}
        catalog, database, region = [""], [""], [""]
        _util.fill_datasource_defaults(ds, catalog, database, region)
        self.assertEqual((catalog[0], database[0], region[0]),
                         ("cat1", "main", "eu-west-1"))
        # уже заданные значения не перетираются
        catalog2, database2, region2 = ["keep"], ["keep"], ["keep"]
        _util.fill_datasource_defaults(ds, catalog2, database2, region2)
        self.assertEqual((catalog2[0], database2[0], region2[0]), ("keep", "keep", "keep"))
        # нет значения в корне — берётся defaultDatabase из jsonData
        database3 = [""]
        _util.fill_datasource_defaults({"jsonData": {"defaultDatabase": "dd"}}, [""],
                                       database3, [""])
        self.assertEqual(database3[0], "dd")
        self.assertEqual(_util.json_data_string({"jsonData": {"a": 1}}, "a"), "")

    def test_s4g_time_parsing_and_relative_shift(self):
        from datetime import datetime, timezone

        from mcpg.tools import _util

        dt = _util.parse_rfc3339("2026-10-20T10:00:00Z")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.tzinfo, timezone.utc)
        self.assertEqual(_util.unix_millis(dt), 1792490400000)
        self.assertEqual(_util.parse_rfc3339("2026-10-20T10:00:00.123456789Z").second, 0)
        self.assertEqual(_util.parse_rfc3339("2026-10-20T13:00:00+03:00"), dt)
        self.assertIsNone(_util.parse_rfc3339("не дата"))
        self.assertIsNone(_util.parse_rfc3339(""))

        now = datetime(2026, 10, 20, 10, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(_util.relative_shift("now", now=now), now)
        self.assertEqual(_util.relative_shift("now-1h", now=now).hour, 9)
        self.assertEqual(_util.relative_shift("now+30m", now=now).minute, 30)
        self.assertEqual(_util.relative_shift("now-2d", now=now).day, 18)
        self.assertIsNone(_util.relative_shift("now-2y", now=now))
        self.assertIsNone(_util.relative_shift("2026-10-20T10:00:00Z", now=now))

    def test_s4g_tool_result_envelope(self):
        from mcpg.tools import _util

        env = _util.ToolResult(payload={"a": 1}, tool="x").to_mcp()
        self.assertFalse(env["isError"])
        self.assertEqual(env["content"][0]["type"], "text")
        self.assertEqual(json.loads(env["content"][0]["text"]), {"a": 1})
        self.assertEqual(_util.list_result("items", [1, 2]).payload, {"items": [1, 2]})


# --- S4h: домены пакета 2 (datasource, folder, search, user, snapshot, provisioning)


class Package2DomainTests(unittest.TestCase):
    """S-4h: домены пакета 2 З-2 — поведение по SDD и исходнику Go, без сети.

    Сеть подменена ``mcpg.testing.mocks.FakeOpener``. Проверяется:

      * ``datasource``: фильтр type/name (без регистра) + пагинация ``limit``/``offset``
        и ``hasMore``; ``create`` — двухшаговый флоу (guidance → создание) с переносом
        ``fields`` в ``jsonData`` и ОТБРОСОМ секретов; ``get`` — приоритет ``uid``,
        текст 404 Go; ``check_datasources_health`` — агрегаты healthy/unhealthy/unknown
        и страница по 10; guidance-сборка (общие поля, фильтры virtual/сложных);
      * ``folder``: ``title`` обязателен до сети, ``uid``/``parentUid`` только непустые;
      * ``search``: ``type=dash-db``/``dash-folder``, ``limit`` 50/потолок 100,
        ``page`` по умолчанию 1, ``hasMore`` только у дашбордов, slug-хиты без пустых полей;
      * ``user``: ``currentOrgId`` из ``/api/org``, ``orgs`` из ``/api/user/orgs``,
        ``usage`` только при >1 организации;
      * ``snapshot``: пути GET/POST/DELETE, экранирование ключа, обязательность
        ``key``/``deleteKey`` для внешнего снимка, текст ошибки статуса;
      * ``provisioning``: namespace из ``/api/frontend/settings`` и ``org-N``,
        защитные проверки slug/path до сети, разбор 4xx-``Status`` в ``valid:false``.

    Тест красный без реализации домена: при каркасе обработчики — заглушки
    (``ToolNotImplementedError`` на первом вызове).
    """

    @staticmethod
    def _ctx(responder, *, org_id: int = 0, dynamic: bool = True):
        from mcpg.clients.transport import HttpTransport
        from mcpg.core.config import Config
        from mcpg.core.context import ToolContext
        from mcpg.testing.mocks import FakeOpener

        cfg = Config(url="http://grafana.test:3000", api_key="k", org_id=5,
                     dynamic_multi_org=dynamic)
        opener = FakeOpener(responder)
        transport = HttpTransport(cfg, opener=opener)
        ctx = ToolContext(cfg=cfg, org_id=org_id)

        class _Client:
            def api_request(self, method, path, *, params=None, body=None, org=None,
                            extra_headers=None):
                return transport.request(method, path, params=params, json_body=body,
                                         org=org, raise_for_status=False)

        ctx.grafana = lambda: _Client()  # type: ignore[assignment]
        return ctx, opener

    @staticmethod
    def _call(name: str, payload: dict, ctx):
        from mcpg.tools.registry import default_registry

        reg = default_registry()
        contract = reg.get(name).contract
        args = dict(payload, **{"__tool__": name, "__contract__": contract})
        return reg.get(name).handler(args, ctx)

    @staticmethod
    def _json_env(env: dict) -> dict:
        return json.loads(env["content"][0]["text"])

    # --- datasource ---------------------------------------------------------
    def test_s4h_datasource_list_filter_pagination(self):
        from mcpg.clients.transport import HttpResponse

        payload = [
            {"id": 1, "uid": "p1", "name": "Prometheus Prod", "type": "prometheus",
             "isDefault": True},
            {"id": 2, "uid": "l1", "name": "loki-prod-us", "type": "loki"},
            {"id": 3, "uid": "p2", "name": "prometheus-dev", "type": "prometheus"},
        ]
        seen = {}

        def responder(req):
            seen["url"] = req.url
            seen["org"] = req.headers.get("X-Grafana-Org-Id")
            return HttpResponse(200, {}, json.dumps(payload).encode(), req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("list_datasources",
                                        {"type": "PROM", "limit": 1, "orgId": 9}, ctx))
        self.assertEqual(out["total"], 2, "фильтр по типу должен быть без учёта регистра")
        self.assertEqual([d["uid"] for d in out["datasources"]], ["p1"])
        self.assertTrue(out["hasMore"])
        self.assertEqual(seen["org"], "9")
        self.assertIn("/api/datasources", seen["url"])

        # 'prod' — только p1 (Prometheus Prod) и l1 (loki-prod-us); 'prometheus-dev'
        # не содержит 'prod'. offset=1 → ['l1'], limit=50 → hasMore=false
        out2 = self._json_env(self._call("list_datasources", {"name": "prod", "offset": 1},
                                         ctx))
        self.assertEqual(out2["total"], 2, "фильтр по имени без учёта регистра ('prod')")
        self.assertEqual([d["uid"] for d in out2["datasources"]], ["l1"])
        self.assertFalse(out2["hasMore"])
        out3 = self._json_env(self._call("list_datasources", {"name": "prod", "offset": 0},
                                         ctx))
        self.assertEqual([d["uid"] for d in out3["datasources"]], ["p1", "l1"])
        self.assertEqual(set(out3["datasources"][0]),
                         {"id", "uid", "name", "type", "isDefault"},
                         "сводка datasource должна быть slim (id/uid/name/type/isDefault)")

        # ФИКСТУРА «фильтр + пагинация» — ред. 2026-10-21 (задание Версты п.3).
        # Прежняя версия не ловила мутацию «фильтр по уже срезанной странице при
        # верном total»: в ней было 4 совпадения и offset=3 — мутация тоже давала
        # ['late']. Усиление:
        #   * 6 совпадений (k1…k6) + 3 несовпадения, хвостовое совпадение 'late'
        #     стоит ПОСЛЕ первой страницы всего списка (индекс 7, предел страницы 3);
        #   * запрос limit=2, offset=3 → offset попадает ВНУТРЬ совпадений
        #     (страница — k4,k5), а 'late' отбрасывается лимитом;
        #   * контроль без фильтра (offset=3, limit=1) указывает на 4-й элемент
        #     живого окна списка (k4) — тот же порядок «окно → фильтр» даёт здесь
        #     k1, то есть контроль различает порядки операций;
        #   * total у мутанта совпадает с корректным (total считается по полному
        #     списку), поэтому именно элемент (а не total) — отсекающая проверка.
        #   РЕД. 3 (2026-10-21). Замер показал: прошлая редакция (k1…k6 все с именем
        #   «Prometheus Prod», offset=3) ловила мутанта не по фильтрации, а по
        #   пересечению множеств «окно списка» и «совпадения» — у мутанта страница
        #   оконных k4,k5 случайно совпадала с правильной. Новая фикстура разводит
        #   множества и порядок:
        #   * совпадения 'prod' стоят МЕЖДУ несовпадениями — окно offset=2,limit=2
        #     даёт [dash, other] (0 совпадений), правильная страница — [k2,k3];
        #   * мутант «фильтр по срезанной странице» вернёт ПУСТУЮ страницу при
        #     верном total=6 → красный; эталон — [k2,k3] → зелёный;
        #   * 'late' (7-е совпадение) — ПОСЛЕ окна, доказывает, что total считается
        #     по полному списку, а не по странице.
        big = [{"id": 1, "uid": "n0", "name": "Alpha", "type": "loki"},
               {"id": 2, "uid": "dash", "name": "Dashboards", "type": "dash"},
               {"id": 3, "uid": "other", "name": "Other", "type": "loki"}]
        big += [{"id": 10 + i, "uid": f"k{i}", "name": f"Prometheus Prod {i}",
                 "type": "prometheus"} for i in range(1, 7)]
        big += [{"id": 30, "uid": "late", "name": "loki-prod-us", "type": "loki"},
                {"id": 31, "uid": "tail", "name": "Tempo", "type": "tempo"}]
        self.assertEqual(len(big), 11)
        self.assertEqual([d["uid"] for d in big[2:4]], ["other", "k1"],
                         "окно offset=2,limit=2 обязано быть [other, k1]")

        def responder_big(req):
            return HttpResponse(200, {}, json.dumps(big).encode(), req.url)

        ctx_big, _ = self._ctx(responder_big)
        # Запрос: offset=2, limit=2. Окно ЖИВОГО списка — [dash, other] (0 совпадений),
        # совпадения 'prod' — k1…k6 + late (6+1=7). Правильная страница offset=2 —
        # k3,k4 (живой замер 21.10; до правки ожидал k2,k3 — смещение на 1 из-за
        # 'other'); мутант «фильтр внутри окна» вернёт [] при total=7.
        out4 = self._json_env(self._call("list_datasources",
                                         {"name": "prod", "limit": 2, "offset": 2}, ctx_big))
        self.assertEqual([d["uid"] for d in out4["datasources"]], ["k3", "k4"],
                         "фильтр применён не ко всему списку, а к срезанной странице "
                         f"(получено {[d['uid'] for d in out4['datasources']]})")
        self.assertEqual(out4["total"], 7,
                         "total считается по полному списку совпадений (k1…k6 + late)")
        # Второе свойство страницы: смещение на 2 даёт РАЗНЫЕ элементы, а не одни
        # и те же (мутант «индексы внутри окна» с limit=1 вернул бы тот же элемент).
        out4b = self._json_env(self._call("list_datasources",
                                          {"name": "prod", "limit": 1, "offset": 2}, ctx_big))
        self.assertEqual([d["uid"] for d in out4b["datasources"]], ["k3"],
                         "offset=2 при фильтре — 3-е совпадение по счёту (k3), а не 1-е")
        self.assertEqual([d["uid"] for d in out4["datasources"]][0],
                         out4b["datasources"][0]["uid"],
                         "страница offset=2,limit=2 начинается с того же, что offset=2,limit=1")
        # offset=2 + limit=2 при 7 совпадениях → 2+2=4 < 7, хвост (k4…late) есть.
        self.assertTrue(out4["hasMore"],
                        "offset=2 + limit=2 при 7 совпадениях: остаётся 3 → hasMore")
        # Контроль: без фильтра offset=2,limit=2 — окно живого списка [other, k1].
        # Различает ли порядки операций: у мутанта оконная страница после фильтра
        # по 'prod' пуста, у эталона — k2,k3; контроль фиксирует, что окно списка
        # в этой позиции НЕ содержит совпадений (то есть отсекает именно фильтрация).
        out5 = self._json_env(self._call("list_datasources",
                                         {"limit": 2, "offset": 2}, ctx_big))
        self.assertEqual([d["uid"] for d in out5["datasources"]], ["other", "k1"],
                         "offset без фильтра — элементы живого окна списка")
        self.assertEqual(out5["total"], 11)
        self.assertTrue(out5["hasMore"])
        # Отсекающее свойство фикстуры (замер 21.10): окно списка и страница
        # совпадений НЕ совпадают. Только у эталона в окне есть совпадение с фильтром
        # (k1), у мутанта окно после фильтра пусто → страница мутанта [] != [k3,k4].
        win_uids = {d["uid"] for d in out5["datasources"]}
        prod_uids = {d["uid"] for d in big if "prod" in d["name"].lower()}
        self.assertNotEqual(
            win_uids, {d["uid"] for d in out4["datasources"]},
            "окно списка совпало со страницей совпадений — мутант пройдёт по "
            "совпадению множеств, а не по порядку операций")
        self.assertEqual(len(win_uids & prod_uids), 1,
                         "в окне обязано быть ровно одно совпадение (k1), иначе "
                         "контроль не различает «окно → фильтр» и «фильтр → окно»")

    def test_s4h_datasource_create_two_step_and_secrets_dropped(self):
        from mcpg.clients.transport import HttpResponse

        created = {}

        def responder(req):
            if req.method == "GET" and "/health" in req.url:
                return HttpResponse(200, {}, b'{"status":"OK","message":"ok"}', req.url)
            if req.method == "POST" and req.url.endswith("/api/datasources"):
                created["body"] = json.loads(req.body.decode())
                return HttpResponse(200, {}, json.dumps({
                    "id": 7, "name": "prom", "message": "Datasource added",
                    "datasource": {"uid": "new-uid"},
                }).encode(), req.url)
            return HttpResponse(404, {}, b"{}", req.url)

        ctx, _ = self._ctx(responder)
        guidance = self._json_env(self._call("create_datasource", {"type": "prometheus"}, ctx))
        self.assertEqual(guidance["type"], "prometheus")
        self.assertEqual(guidance["phase"], "schema")
        self.assertTrue(guidance["fields"], "guidance без полей схемы")
        keys = [f["key"] for f in guidance["fields"]]
        for common in ("uid", "isDefault"):
            self.assertIn(common, keys, "общие поля (uid/isDefault) должны быть в guidance")
        self.assertEqual(created, {}, "первый шаг не должен ничего создавать")

        res = self._json_env(self._call("create_datasource", {
            "type": "prometheus", "name": "prom", "schemaReviewed": True,
            "fields": {"url": "http://prom:9090", "httpMethod": "POST",
                       "basicAuthUser": "admin", "unknownField": "x",
                       "secureField": "SECRET"},
        }, ctx))
        self.assertEqual(res["uid"], "new-uid")
        self.assertEqual(res["health"]["status"], "OK")
        self.assertEqual(res["phase"], "created")
        body = created["body"]
        self.assertEqual(body["url"], "http://prom:9090", "root-поле url не перенесено")
        self.assertEqual(body["access"], "proxy")
        self.assertEqual(body["jsonData"].get("httpMethod"), "POST")
        self.assertNotIn("basicAuthUser", json.dumps(body), "PII-поле не должно попадать в тело")
        self.assertNotIn("unknownField", json.dumps(body))
        self.assertNotIn("SECRET", json.dumps(body), "секрет не должен уходить в тело")

    def test_s4h_datasource_get_by_uid_priority_and_404(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools._util import ToolError

        def ok(req):
            return HttpResponse(200, {}, b'{"uid":"abc","type":"loki"}', req.url)

        ctx, opener = self._ctx(ok)
        out = self._json_env(self._call("get_datasource", {"uid": "abc", "name": "zzz"}, ctx))
        self.assertEqual(out["uid"], "abc")
        self.assertIn("/api/datasources/uid/abc", opener.requests[0].url,
                      "uid должен иметь приоритет над name")

        ctx, _ = self._ctx(lambda req: HttpResponse(404, {}, b"{}", req.url))
        with self.assertRaises(ToolError) as exc:
            self._call("get_datasource", {"uid": "nope"}, ctx)
        self.assertIn("datasource with UID 'nope' not found", str(exc.exception))

    def test_s4h_datasource_health_aggregates(self):
        from mcpg.clients.transport import HttpResponse

        items = [{"uid": "ok1", "name": "a", "type": "prometheus"},
                 {"uid": "bad1", "name": "b", "type": "loki"},
                 {"uid": "nob", "name": "c", "type": "alertmanager"}]

        def responder(req):
            if req.url.endswith("/api/datasources"):
                return HttpResponse(200, {}, json.dumps(items).encode(), req.url)
            if req.url.endswith("/api/frontend/settings"):
                return HttpResponse(200, {}, json.dumps({"datasources": [
                    {"uid": "nob", "meta": {"backend": False}}]}).encode(), req.url)
            if req.url.endswith("/health"):
                if "/ok1/" in req.url:
                    return HttpResponse(200, {}, b'{"status":"OK","message":"ok"}', req.url)
                return HttpResponse(500, {}, b'{"message":"boom"}', req.url)
            return HttpResponse(404, {}, b"{}", req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("check_datasources_health", {}, ctx))
        self.assertEqual((out["healthy"], out["unhealthy"], out["unknown"]), (1, 1, 1))
        self.assertEqual((out["total"], out["checked"], out["hasMore"]), (3, 3, False))
        by_uid = {r["uid"]: r for r in out["results"]}
        self.assertEqual(by_uid["nob"]["status"], "UNKNOWN")
        self.assertIn("error", by_uid["bad1"], "сбой health-эндпоинта должен попасть в error")

    def test_s4h_datasource_schema_guidance_filters(self):
        from mcpg.tools import datasource as ds_mod

        schema = {
            "pluginType": "x", "pluginName": "X",
            "fields": [
                {"id": "jsonData.secret", "key": "secret", "label": "S",
                 "valueType": "string", "target": "secureJsonData"},
                {"id": "jsonData.password", "key": "password", "label": "P",
                 "valueType": "string", "target": "jsonData"},
                {"id": "jsonData.user", "key": "user", "label": "U",
                 "valueType": "string", "target": "jsonData"},
                {"id": "jsonData.exp", "key": "exp", "label": "E",
                 "valueType": "string", "target": "jsonData", "lifecycle": "experimental"},
                {"id": "jsonData.arr", "key": "arr", "label": "A",
                 "valueType": "array", "target": "jsonData"},
                {"id": "jsonData.cond", "key": "cond", "label": "C",
                 "valueType": "string", "target": "jsonData", "dependsOn": "other"},
                {"id": "jsonData.method", "key": "method", "label": "M",
                 "valueType": "string", "target": "jsonData", "required": True,
                 "ui": {"options": [{"label": "GET", "value": "GET"},
                                    {"label": "POST", "value": "POST"}]}},
                {"id": "jsonData.host", "key": "host", "label": "H",
                 "valueType": "string", "target": "jsonData", "section": "server",
                 "dependsOn": "other", "required": True},
            ],
        }
        keys = [f["key"] for f in ds_mod.build_schema_guidance(schema, "create_datasource")["fields"]]
        self.assertIn("method", keys)
        self.assertIn("server.host", keys, "поле секции должно идти как section.key")
        for bad in ("secret", "password", "user", "exp", "arr", "cond"):
            self.assertNotIn(bad, keys, f"поле {bad} не должно попасть в guidance")
        method = [f for f in ds_mod.build_schema_guidance(schema, "c")["fields"]
                  if f["key"] == "method"][0]
        self.assertEqual(method["allowedValues"], ["GET", "POST"])
        self.assertTrue(method.get("required"))
        upd = ds_mod.build_update_schema_guidance(schema)
        self.assertNotIn("uid", [f["key"] for f in upd["fields"]],
                         "в update-guidance поля uid быть не должно")
        self.assertFalse(any(f.get("required") for f in upd["fields"]),
                         "в update-guidance ничего не обязательно")

    def test_s4h_datasource_schemas_bundle(self):
        from mcpg.tools import _ds_schemas

        files = _ds_schemas.schema_files()
        self.assertEqual(len(files), 63, f"набор схем плагинов: {len(files)} вместо 63")
        types = _ds_schemas.known_plugin_types()
        self.assertIn("prometheus", types)
        self.assertIsNone(_ds_schemas.load("no-such-plugin"))
        prom = _ds_schemas.load("prometheus")
        self.assertEqual(prom.get("pluginType"), "prometheus")

    # --- folder -------------------------------------------------------------
    def test_s4h_folder_create(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools._util import ToolError

        bodies = []

        def responder(req):
            bodies.append(json.loads(req.body.decode()))
            return HttpResponse(200, {}, b'{"id":1,"uid":"f1","title":"Ops"}', req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("create_folder",
                                        {"title": "Ops", "uid": "", "parentUid": "p"}, ctx))
        self.assertEqual(out["title"], "Ops")
        self.assertEqual(bodies[0], {"title": "Ops", "parentUid": "p"},
                         "пустой uid не должен попадать в тело")

        ctx, _ = self._ctx(responder)
        before = len(bodies)
        with self.assertRaises(ToolError) as exc:
            self._call("create_folder", {"title": ""}, ctx)
        self.assertEqual(str(exc.exception), "title is required")
        self.assertEqual(len(bodies), before, "валидация title должна идти до сети")

    # --- search -------------------------------------------------------------
    def test_s4h_search_dashboards_and_folders(self):
        from mcpg.clients.transport import HttpResponse

        hits = [{"uid": "d1", "title": "T", "url": "/d/d1", "type": "dash-db",
                 "folderUid": "f1", "folderTitle": "F", "tags": ["x"],
                 "description": ""}]
        urls = []

        def responder(req):
            urls.append(req.url)
            return HttpResponse(200, {}, json.dumps(hits).encode(), req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("search_dashboards", {
            "query": "q", "folderUid": "f1", "tag": ["a", "b"], "starred": True,
            "limit": 500, "page": 0}, ctx))
        self.assertIn("type=dash-db", urls[0])
        self.assertIn("folderUIDs=f1", urls[0])
        self.assertIn("limit=100", urls[0], "потолок limit 100 не применён")
        self.assertIn("page=1", urls[0], "page по умолчанию должен быть 1")
        self.assertIn("starred=true", urls[0])
        self.assertEqual(out["total"], 1)
        self.assertFalse(out["hasMore"])
        self.assertEqual(out["dashboards"][0]["tags"], ["x"])
        self.assertNotIn("description", out["dashboards"][0], "пустое поле не должно выводиться")

        ctx, _ = self._ctx(responder)
        out2 = self._json_env(self._call("search_folders", {"query": "ops"}, ctx))
        self.assertIn("type=dash-folder", urls[-1])
        self.assertNotIn("hasMore", out2, "у поиска папок hasMore не отдаётся")
        self.assertEqual(out2["total"], 1)

    # --- user ---------------------------------------------------------------
    def test_s4h_user_info(self):
        from mcpg.clients.transport import HttpResponse

        def responder(req):
            if req.url.endswith("/api/user/orgs"):
                return HttpResponse(200, {}, json.dumps([
                    {"orgId": 1, "name": "Main", "role": "Admin"},
                    {"orgId": 5, "name": "Team", "role": "Viewer"}]).encode(), req.url)
            if req.url.endswith("/api/user"):
                return HttpResponse(200, {}, json.dumps({
                    "login": "cio", "email": "cio@example", "name": "CIO",
                    "isGrafanaAdmin": True, "orgId": 1}).encode(), req.url)
            if req.url.endswith("/api/org"):
                return HttpResponse(200, {}, b'{"id":1,"name":"Main"}', req.url)
            return HttpResponse(404, {}, b"{}", req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("user_info", {}, ctx))
        self.assertEqual(out["login"], "cio")
        self.assertTrue(out["isGrafanaAdmin"])
        self.assertEqual(out["currentOrgId"], 1)
        self.assertEqual([o["orgId"] for o in out["orgs"]], [1, 5])
        self.assertIn("Per-call organization selection is enabled", out["usage"])

        # одна организация — подсказки по переключению быть не должно
        def one_org(req):
            if req.url.endswith("/api/user/orgs"):
                return HttpResponse(200, {}, b'[{"orgId":1,"name":"Main","role":"Admin"}]',
                                    req.url)
            return responder(req)

        ctx, _ = self._ctx(one_org)
        out2 = self._json_env(self._call("user_info", {}, ctx))
        self.assertNotIn("usage", out2)

    # --- snapshot -----------------------------------------------------------
    def test_s4h_snapshot_paths_and_validation(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools._util import ToolError

        calls = []

        def responder(req):
            calls.append((req.method, req.url))
            if req.method == "GET" and "/api/dashboard/snapshots" in req.url:
                return HttpResponse(200, {}, b'[{"id":1,"key":"k1","name":"s"}]', req.url)
            if req.method == "GET":
                return HttpResponse(200, {}, b'{"meta":{},"dashboard":{}}', req.url)
            if req.method == "POST":
                return HttpResponse(200, {}, b'{"key":"k2","url":"u","deleteUrl":"d","id":2}',
                                    req.url)
            return HttpResponse(200, {}, b'{"message":"Snapshot deleted","id":1}', req.url)

        ctx, _ = self._ctx(responder)
        listed = self._json_env(self._call("list_snapshots", {"query": " sp ", "limit": 5}, ctx))
        self.assertEqual(listed[0]["key"], "k1")
        self.assertIn("query=sp", calls[-1][1], "query должен обрезаться и передаваться")
        self.assertIn("limit=5", calls[-1][1])

        self._call("get_snapshot", {"key": "a/b"}, ctx)
        self.assertEqual(calls[-1], ("GET", "http://grafana.test:3000/api/snapshots/a%2Fb"))

        self._call("delete_snapshot", {"key": "k1"}, ctx)
        self.assertEqual(calls[-1][0], "DELETE")

        created = self._json_env(self._call("create_snapshot",
                                           {"dashboard": {"title": "D"}}, ctx))
        self.assertEqual(created["key"], "k2")

        for payload, msg in (({"dashboard": {}}, "dashboard is required"),
                             ({"dashboard": {"a": 1}, "external": True},
                              "key is required when external is true"),
                             ({"dashboard": {"a": 1}, "external": True, "key": "k"},
                              "deleteKey is required when external is true")):
            ctx, _ = self._ctx(responder)
            with self.assertRaises(ToolError) as exc:
                self._call("create_snapshot", payload, ctx)
            self.assertEqual(str(exc.exception), msg)

    # --- provisioning -------------------------------------------------------
    def test_s4h_provisioning_namespace_and_validation(self):
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools import provisioning as prov
        from mcpg.tools._util import ToolError

        self.assertEqual(prov.org_namespace(1), "default")
        self.assertEqual(prov.org_namespace(0), "default")
        self.assertEqual(prov.org_namespace(7), "org-7")

        seen = []

        def responder(req):
            seen.append(req.url)
            if req.url.endswith("/api/frontend/settings"):
                return HttpResponse(200, {}, b'{"namespace":"stacks-42"}', req.url)
            if "/apis/provisioning.grafana.app" in req.url:
                return HttpResponse(200, {}, json.dumps({"items": [{
                    "metadata": {"name": "repo1"},
                    "spec": {"title": "R", "type": "github",
                             "github": {"url": "https://git/x", "branch": "main",
                                        "path": "dash"},
                             "sync": {"enabled": True}},
                    "status": {"health": {"healthy": True}, "sync": {"state": "synced"}},
                }]}).encode(), req.url)
            return HttpResponse(404, {}, b"{}", req.url)

        ctx, _ = self._ctx(responder)
        repos = self._json_env(self._call("list_provisioning_repositories", {}, ctx))
        self.assertIn("/namespaces/stacks-42/repositories", seen[-1],
                      "namespace должен браться из /api/frontend/settings")
        self.assertEqual(repos[0]["name"], "repo1")
        self.assertEqual((repos[0]["url"], repos[0]["branch"], repos[0]["path"]),
                         ("https://git/x", "main", "dash"))
        self.assertTrue(repos[0]["healthy"])

        # namespace по org, если settings его не отдаёт
        def settings_without_ns(req):
            if req.url.endswith("/api/frontend/settings"):
                return HttpResponse(200, {}, b'{"buildInfo":{"version":"9.0.0"}}', req.url)
            return responder(req)

        ctx, _ = self._ctx(settings_without_ns)
        self._call("list_provisioning_repositories", {"orgId": 7}, ctx)
        self.assertIn("/namespaces/org-7/repositories", seen[-1])

        # защитные проверки до сети
        ctx, _ = self._ctx(responder)
        before = len(seen)
        for payload, msg in (({"repo": "a/b", "path": "x.json"},
                              "repo must not contain path separators"),
                             ({"repo": "..", "path": "x.json"},
                              "repo must not be a relative-directory reference"),
                             ({"repo": "r", "path": "a/../b.json"},
                              "path must not contain relative-directory segments"),
                             ({"repo": "r", "path": "/"},
                              "path must reference a file")):
            with self.assertRaises(ToolError) as exc:
                self._call("validate_provisioning_file", payload, ctx)
            self.assertEqual(str(exc.exception), msg)
        self.assertEqual(len(seen), before, "валидация должна идти до сетевых вызовов")

    def test_s4h_provisioning_validation_4xx_status(self):
        from mcpg.clients.transport import HttpResponse

        def responder(req):
            if req.url.endswith("/api/frontend/settings"):
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            return HttpResponse(422, {}, json.dumps({
                "kind": "Status", "status": "Failure", "message": "invalid",
                "details": {"causes": [
                    {"field": "spec.title", "message": "required", "reason": "FieldValueRequired"},
                    {"field": "spec.uid", "message": "too long", "reason": "FieldValueInvalid"},
                ]},
            }).encode(), req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("validate_provisioning_file",
                                        {"repo": "r", "path": "folder/x.json"}, ctx))
        self.assertFalse(out["valid"])
        self.assertEqual(len(out["errors"]), 2)
        self.assertEqual(out["errors"][0]["field"], "spec.title")
        self.assertEqual(out["errors"][1]["reason"], "FieldValueInvalid")

    # --- provisioning: успешный ответ --------------------------------------
    def test_s4h_provisioning_validation_success(self):
        from mcpg.clients.transport import HttpResponse

        def responder(req):
            if req.url.endswith("/api/frontend/settings"):
                return HttpResponse(200, {}, b'{"namespace":"default"}', req.url)
            self.assertIn("?ref=main", req.url)
            return HttpResponse(200, {}, json.dumps({
                "errors": [],
                "resource": {"action": "update", "type": {"kind": "Dashboard",
                                                          "group": "dashboard.grafana.app"}},
            }).encode(), req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("validate_provisioning_file",
                                        {"repo": "r", "path": "/folder/x.json",
                                         "ref": "main"}, ctx))
        self.assertTrue(out["valid"])
        self.assertEqual(out["action"], "update")
        self.assertEqual(out["type"]["kind"], "Dashboard")


class Package1W4DomainTests(unittest.TestCase):
    """S-4i: домены В4-пакет1 (admin / on_call / agento11y) — поведение по Go, без сети.

    Сеть подменена ``FakeOpener``; проверяется путь запроса (метод/URL/параметры),
    разбор ответа, ошибка бэкенда (≥400 → ``BackendError`` с текстом
    ``<what> returned status N: …``) и пагинация/курсор там, где она есть.

    Красный без реализации: на каркасе обработчики — заглушки
    (``ToolNotImplementedError``), модуль без реализации не проходит ни один тест.
    """

    @staticmethod
    def _ctx(responder, *, org_id: int = 0, url: str = "http://grafana.test:3000"):
        from mcpg.clients.transport import HttpTransport
        from mcpg.core.config import Config
        from mcpg.core.context import ToolContext
        from mcpg.testing.mocks import FakeOpener

        cfg = Config(url=url, api_key="k", org_id=5, dynamic_multi_org=True)
        opener = FakeOpener(responder)
        transport = HttpTransport(cfg, opener=opener)
        ctx = ToolContext(cfg=cfg, org_id=org_id)

        class _Client:
            def api_request(self, method, path, *, params=None, body=None, org=None,
                            extra_headers=None):
                return transport.request(method, path, params=params, json_body=body,
                                         org=org, raise_for_status=False)

        ctx.grafana = lambda: _Client()  # type: ignore[assignment]
        return ctx, opener

    @staticmethod
    def _call(name: str, payload: dict, ctx):
        from mcpg.tools.registry import default_registry

        reg = default_registry()
        contract = reg.get(name).contract
        args = dict(payload, **{"__tool__": name, "__contract__": contract})
        return reg.get(name).handler(args, ctx)

    @staticmethod
    def _json_env(env: dict) -> Any:
        return json.loads(env["content"][0]["text"])

    # --- admin --------------------------------------------------------------
    def test_s4i_admin_list_teams_path_and_query(self):
        """``list_teams``: GET ``/api/teams/search``, ``query`` только непустым."""
        from mcpg.clients.transport import HttpResponse

        seen = {}

        def responder(req):
            seen["url"], seen["method"] = req.url, req.method
            return HttpResponse(200, {}, json.dumps(
                {"totalCount": 1, "teams": [{"id": 3, "name": "platform"}]}).encode(),
                req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("list_teams", {}, ctx))
        self.assertEqual(seen["method"], "GET")
        self.assertIn("/api/teams/search", seen["url"])
        self.assertNotIn("query=", seen["url"], "пустой query не передаётся")
        self.assertEqual(out["totalCount"], 1, "ответ Go-модели отдаётся как есть")

        self._json_env(self._call("list_teams", {"query": "plat form"}, ctx))
        self.assertIn("query=plat", seen["url"])
        self.assertIn("form", seen["url"])

    def test_s4i_admin_list_users_by_org_limits_and_page(self):
        """``list_users_by_org``: ``perpage`` 100 по умолчанию, потолок 1000, ``page`` ≥1."""
        from mcpg.clients.transport import HttpResponse

        urls: list[str] = []

        def responder(req):
            urls.append(req.url)
            return HttpResponse(200, {}, b'{"totalCount":0,"users":[],"page":1,"perPage":100}',
                                req.url)

        ctx, _ = self._ctx(responder)
        self._json_env(self._call("list_users_by_org", {}, ctx))
        self.assertIn("/api/org/users/search", urls[-1])
        self.assertIn("perpage=100", urls[-1], "умолчание limit = 100 (Go)")
        self.assertIn("page=1", urls[-1], "page по умолчанию 1")
        self._json_env(self._call("list_users_by_org", {"limit": 5000, "page": -3}, ctx))
        self.assertIn("perpage=1000", urls[-1], "потолок limit = 1000 (Go)")
        self.assertIn("page=1", urls[-1], "page<1 приводится к 1")
        self._json_env(self._call("list_users_by_org", {"limit": "7", "page": 2}, ctx))
        self.assertIn("perpage=7", urls[-1])
        self.assertIn("page=2", urls[-1])
        # профиль dmo объявляет только orgId — аргументы вне схемы не передаются
        self.assertNotIn("limit=", urls[-1].replace("perpage=", ""))

    def test_s4i_admin_roles_paths_and_bodies(self):
        """Роли: путь ``/roles/{uid}`` с экранированием, тела поиска ``user_ids``/``team_ids``."""
        from mcpg.clients.transport import HttpResponse

        calls: list[dict] = []

        def responder(req):
            calls.append({"method": req.method, "url": req.url, "body": req.body})
            if "/assignments" in req.url or req.url.endswith(("/roles/r 1", "/roles/r%201")):
                return HttpResponse(200, {}, b'{"uid":"r1"}', req.url)
            if "roles/search" in req.url:
                return HttpResponse(200, {}, b'{"1":[{"uid":"a"}]}', req.url)
            return HttpResponse(200, {}, b'[{"uid":"a","name":"Admin"}]', req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("list_all_roles", {}, ctx))
        self.assertEqual(calls[-1]["method"], "GET")
        self.assertIn("/api/access-control/roles", calls[-1]["url"])
        self.assertNotIn("delegatable", calls[-1]["url"], "флаг не передан → не передаётся")
        self.assertEqual(out, [{"uid": "a", "name": "Admin"}], "список ролей — как есть")

        self._json_env(self._call("list_all_roles", {"delegatableOnly": True}, ctx))
        self.assertIn("delegatable=true", calls[-1]["url"])
        self._json_env(self._call("list_all_roles", {"delegatableOnly": False}, ctx))
        self.assertNotIn("delegatable", calls[-1]["url"])

        self._json_env(self._call("get_role_details", {"roleUID": "r 1"}, ctx))
        self.assertTrue(calls[-1]["url"].endswith("/api/access-control/roles/r%201"),
                        f"uid экранируется (PathEscape): {calls[-1]['url']}")
        self._json_env(self._call("get_role_assignments", {"roleUID": "r1"}, ctx))
        self.assertTrue(calls[-1]["url"].endswith("/roles/r1/assignments"))

        roles = self._json_env(self._call("list_user_roles", {"userIds": [1, "2"]}, ctx))
        self.assertEqual(calls[-1]["method"], "POST")
        self.assertTrue(calls[-1]["url"].endswith(
            "/api/access-control/users/roles/search"))
        self.assertEqual(json.loads(calls[-1]["body"]), {"user_ids": [1, 2]},
                         "тело Go RolesSearchQuery — snake_case и целые")
        self.assertEqual(roles, {"1": [{"uid": "a"}]})

        self._json_env(self._call("list_team_roles", {"teamIds": [9]}, ctx))
        self.assertTrue(calls[-1]["url"].endswith("/api/access-control/teams/roles/search"))
        self.assertEqual(json.loads(calls[-1]["body"]), {"team_ids": [9]})

    def test_s4i_admin_id_validation_before_network(self):
        """Не-целые ID и пустые обязательные аргументы — ошибка ДО сети."""
        from mcpg.tools._util import ToolError

        ctx, opener = self._ctx(lambda req: None)
        with self.assertRaises(ToolError):
            self._call("list_user_roles", {"userIds": ["x"]}, ctx)
        with self.assertRaises(ToolError):
            self._call("get_role_details", {"roleUID": ""}, ctx)
        with self.assertRaises(ToolError):
            self._call("get_resource_permissions", {"resource": "dashboard"}, ctx)
        self.assertEqual(opener.requests, [], "проверки обязаны идти до сети")

    def test_s4i_admin_resource_permissions_and_description(self):
        """``get_resource_permissions`` 404 → ``resource not found``; описание — путь."""
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools._util import ToolError

        urls: list[str] = []
        mode = {"status": 200}

        def responder(req):
            urls.append(req.url)
            if mode["status"] == 404:
                return HttpResponse(404, {}, b'{"message":"not found"}', req.url)
            if req.url.endswith("/description"):
                return HttpResponse(200, {}, b'{"assignments":[],"permissions":[]}', req.url)
            return HttpResponse(200, {}, b'[{"id":1,"permissions":["View"]}]', req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("get_resource_permissions",
                                        {"resource": "dashboards", "resourceId": "a/b"}, ctx))
        self.assertTrue(urls[-1].endswith("/api/access-control/dashboards/a%2Fb"),
                        "resourceId экранируется как сегмент пути")
        self.assertEqual(out[0]["permissions"], ["View"])
        self._json_env(self._call("get_resource_description",
                                  {"resourceType": "dashboards"}, ctx))
        self.assertTrue(urls[-1].endswith("/api/access-control/dashboards/description"))
        mode["status"] = 404
        with self.assertRaises(ToolError) as err:
            self._call("get_resource_permissions",
                       {"resource": "dashboards", "resourceId": "zz"}, ctx)
        self.assertEqual(str(err.exception), "resource not found")

    def test_s4i_admin_backend_error_text(self):
        """Ошибка бэкенда: ``BackendError`` с текстом ``<what> returned status 500: …``."""
        from mcpg.clients.transport import HttpResponse
        from mcpg.core.errors import BackendError

        ctx, _ = self._ctx(lambda req: HttpResponse(500, {}, b"boom", req.url))
        with self.assertRaises(BackendError) as err:
            self._call("list_all_roles", {}, ctx)
        self.assertIn("returned status 500", str(err.exception))
        self.assertIn("boom", str(err.exception))

    # --- on_call ------------------------------------------------------------
    @staticmethod
    def _oncall_responder(seen: dict, data: dict, status: int = 200):
        from mcpg.clients.transport import HttpResponse

        def responder(req):
            seen.setdefault("calls", []).append(
                {"method": req.method, "url": req.url, "auth": req.headers.get("Authorization"),
                 "body": req.body})
            if req.url.endswith("/api/plugins/grafana-irm-app/settings"):
                return HttpResponse(200, {}, json.dumps(
                    {"jsonData": {"onCallApiUrl": "http://oncall.test:8080"}}).encode(), req.url)
            if status != 200:
                return HttpResponse(status, {}, b'{"detail":"boom"}', req.url)
            for marker, payload in data.items():
                if marker in req.url:
                    return HttpResponse(200, {}, json.dumps(payload).encode(), req.url)
            return HttpResponse(404, {}, b'{"detail":"Not found"}', req.url)

        return responder

    def test_s4i_oncall_base_url_from_settings(self):
        """Базовый адрес: ``jsonData.onCallApiUrl`` + ``/api/v1``; пусто — текст Go."""
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools._util import ToolError

        ctx, opener = self._ctx(lambda req: HttpResponse(
            200, {}, b'{"jsonData":{}}', req.url))
        with self.assertRaises(ToolError) as err:
            self._call("list_oncall_teams", {}, ctx)
        self.assertIn("OnCall API URL is not set in settings", str(err.exception))

        seen: dict = {}
        ctx2, opener2 = self._ctx(self._oncall_responder(seen, {"teams": {"results": []}}))
        self._json_env(self._call("list_oncall_teams", {}, ctx2))
        urls = [c["url"] for c in seen["calls"]]
        self.assertIn("http://grafana.test:3000/api/plugins/grafana-irm-app/settings", urls)
        self.assertTrue(any(u.startswith("http://oncall.test:8080/api/v1/teams/") for u in urls),
                        f"запрос идёт в публичный OnCall API: {urls}")
        auth = [c["auth"] for c in seen["calls"] if "/api/v1/" in c["url"]][0]
        self.assertEqual(auth, "Bearer k", "OnCall принимает сервисный ключ Grafana")

    def test_s4i_oncall_lists_paths_filters_paging(self):
        """Расписания/команды/пользователи/алерты: пути, фильтры и ``page``."""
        from mcpg.clients.transport import HttpResponse

        seen: dict = {}
        data = {
            "/schedules/s1/": {"id": "s1", "name": "Primary", "team_id": "t1",
                               "time_zone": "UTC",
                               "shifts": ["sh1"], "on_call_now": ["u1", "u2"]},
            "/schedules/": {"results": [{"id": "s1", "name": "Primary", "team_id": "t1",
                                         "time_zone": "UTC", "shifts": None}]},
            "/teams/": {"results": [{"id": "t1", "name": "Platform",
                                     "email": "p@x", "avatar_url": "http://a"}]},
            "/users/u1/": {"id": "u1", "username": "alice", "email": "a@x", "role": "admin"},
            "/users/": {"results": [{"id": "u2", "username": "bob", "email": "",
                                     "role": "user"}]},
            "/alert_groups/": {"results": [{"id": "ag1", "state": "firing",
                                            "alerts_count": 2, "permalinks": {"web": "u"}}]},
        }

        def responder(req):
            seen.setdefault("calls", []).append(req.url)
            if req.url.endswith("/api/plugins/grafana-irm-app/settings"):
                return HttpResponse(200, {}, b'{"jsonData":{"onCallApiUrl":"http://on.test/x/"}}',
                                    req.url)
            path = req.url.split("/api/v1", 1)[1]
            base = path.split("?", 1)[0]
            if base in ("/users/u2/", "/users/u1/"):
                return HttpResponse(404, {}, b'{"detail":"no"}', req.url) \
                    if "u2" in base else HttpResponse(200, {}, json.dumps(data[base]).encode(),
                                                      req.url)
            for marker in sorted(data, key=len, reverse=True):
                if base == marker:
                    return HttpResponse(200, {}, json.dumps(data[marker]).encode(), req.url)
            return HttpResponse(404, {}, b'{"detail":"Not found"}', req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("list_oncall_schedules",
                                        {"teamId": "t1", "page": 2}, ctx))
        self.assertIn("/api/v1/schedules/", seen["calls"][-1],
                      "путь расписаний — коллекция /schedules/")
        self.assertIn("team_id=t1", seen["calls"][-1])
        self.assertIn("page=2", seen["calls"][-1])
        self.assertEqual(out[0]["timezone"], "UTC", "time_zone → timezone")
        self.assertNotIn("shifts", out[0], "null-срез в Go опускается (omitempty)")

        single = self._json_env(self._call("list_oncall_schedules",
                                           {"scheduleId": "s1"}, ctx))
        self.assertIn("/api/v1/schedules/s1/", seen["calls"][-1])
        self.assertEqual(single[0]["shifts"], ["sh1"])

        teams = self._json_env(self._call("list_oncall_teams", {"page": 1}, ctx))
        self.assertIn("/api/v1/teams/", seen["calls"][-1])
        self.assertIn("page=1", seen["calls"][-1])
        self.assertEqual(teams[0]["avatarUrl"], "http://a", "avatar_url → avatarUrl")

        users = self._json_env(self._call("list_oncall_users", {"username": "bob"}, ctx))
        self.assertIn("/api/v1/users/", seen["calls"][-1])
        self.assertIn("username=bob", seen["calls"][-1])
        self.assertEqual(users[0]["username"], "bob")
        one = self._json_env(self._call("list_oncall_users", {"userId": "u1"}, ctx))
        self.assertIn("/api/v1/users/u1/", seen["calls"][-1])
        self.assertEqual(one[0]["role"], "admin")

        # on_call_now = [u1, u2]; чтение u2 падает → пользователь пропускается (Go continue)
        now = self._json_env(self._call("get_current_oncall_users",
                                        {"scheduleId": "s1"}, ctx))
        self.assertEqual(now["scheduleId"], "s1")
        self.assertEqual([u["id"] for u in now["users"]], ["u1"],
                         "ошибка чтения одного пользователя не валит вызов")

        groups = self._json_env(self._call("list_alert_groups",
                                           {"state": "firing", "labels": ["a", "b"],
                                            "startedAt": "1700000000_1700003600"}, ctx))
        url = seen["calls"][-1]
        self.assertIn("/api/v1/alert_groups/", url)
        self.assertIn("state=firing", url)
        self.assertIn("label=a", url)
        self.assertIn("label=b", url)
        self.assertIn("started_at=1700000000_1700003600", url)
        self.assertEqual(groups[0]["alertsCount"], 2)

    def test_s4i_oncall_shift_and_alert_group(self):
        """Смена: ``start`` → ``shiftStart``/``rotationStart``; алерт-группа с ``lastAlert``."""
        seen: dict = {}

        def responder(req):
            seen.setdefault("calls", []).append(req.url)
            if req.url.endswith("/api/plugins/grafana-irm-app/settings"):
                from mcpg.clients.transport import HttpResponse

                return HttpResponse(200, {}, b'{"jsonData":{"onCallApiUrl":"http://on.test"}}',
                                    req.url)
            from mcpg.clients.transport import HttpResponse

            if "/on_call_shifts/sh 1/" in req.url or "/on_call_shifts/sh%201/" in req.url:
                return HttpResponse(200, {}, json.dumps({
                    "id": "sh1", "name": "Daily", "type": "rolling_users", "level": 1,
                    "start": "2026-01-01T00:00:00Z", "frequency": "daily", "interval": 1,
                    "by_day": ["MO"], "week_start": "MO", "rolling_users": [["u1"]],
                    "until": None}).encode(), req.url)
            if "/alert_groups/ag1/" in req.url:
                return HttpResponse(200, {}, json.dumps({
                    "id": "ag1", "state": "acknowledged", "alerts_count": 1,
                    "resolved_at": None, "last_alert": {"id": "al1"}}).encode(), req.url)
            return HttpResponse(404, {}, b'{"detail":"Not found"}', req.url)

        ctx, _ = self._ctx(responder)
        shift = self._json_env(self._call("get_oncall_shift", {"shiftId": "sh 1"}, ctx))
        self.assertIn("/api/v1/on_call_shifts/sh%201/", seen["calls"][-1],
                      "id экранируется как сегмент пути")
        self.assertEqual(shift["shiftStart"], "2026-01-01T00:00:00Z")
        self.assertEqual(shift["rotationStart"], "2026-01-01T00:00:00Z")
        self.assertEqual(shift["priorityLevel"], 1)
        self.assertEqual(shift["until"], "", "null → пустая строка")

        group = self._json_env(self._call("get_alert_group", {"alertGroupId": "ag1"}, ctx))
        self.assertEqual(group["state"], "acknowledged")
        self.assertEqual(group["resolvedAt"], "", "resolved_at без omitempty → \"\"")
        self.assertEqual(group["lastAlert"], {"id": "al1"}, "get отдаёт lastAlert")

    def test_s4i_oncall_update_alert_group_actions_and_readback(self):
        """``update_alert_group``: state → action, POST, перечитывание; сбой чтения — warning."""
        seen: list[dict] = []
        mode = {"readback": 200}

        def responder(req):
            seen.append({"method": req.method, "url": req.url, "body": req.body})
            if req.url.endswith("/api/plugins/grafana-irm-app/settings"):
                from mcpg.clients.transport import HttpResponse

                return HttpResponse(200, {}, b'{"jsonData":{"onCallApiUrl":"http://on.test"}}',
                                    req.url)
            from mcpg.clients.transport import HttpResponse

            if req.method == "POST":
                return HttpResponse(200, {}, b"", req.url)
            if mode["readback"] != 200:
                return HttpResponse(403, {}, b'{"detail":"forbidden"}', req.url)
            return HttpResponse(200, {}, b'{"id":"ag1","state":"resolved"}', req.url)

        ctx, _ = self._ctx(responder)
        out = self._json_env(self._call("update_alert_group",
                                        {"alertGroupId": "ag1", "state": "resolved"}, ctx))
        post = [c for c in seen if c["method"] == "POST"]
        self.assertEqual(len(post), 1)
        self.assertTrue(post[0]["url"].endswith("/api/v1/alert_groups/ag1/resolve"),
                        f"state resolved → action resolve: {post[0]['url']}")
        self.assertIsNone(post[0]["body"], "у действия нет тела")
        self.assertEqual(out["action"], "resolve")
        self.assertTrue(out["updated"])
        self.assertEqual(out["state"], "resolved", "состояние читается обратно")

        for state, action in (("acknowledged", "acknowledge"),
                              ("unacknowledged", "unacknowledge"),
                              ("unresolved", "unresolve")):
            seen.clear()
            self._json_env(self._call("update_alert_group",
                                      {"alertGroupId": "ag1", "state": state}, ctx))
            self.assertTrue([c for c in seen if c["method"] == "POST"][0]["url"]
                            .endswith(f"/alert_groups/ag1/{action}"))

        mode["readback"] = 403
        out2 = self._json_env(self._call("update_alert_group",
                                         {"alertGroupId": "ag1", "state": "resolved"}, ctx))
        self.assertNotIn("state", out2)
        self.assertIn("stateWarning", out2)
        self.assertIn("could not be read back", out2["stateWarning"],
                      "мутация выполнена → ошибка чтения не валит вызов")

    def test_s4i_oncall_bad_state_and_backend_error(self):
        """Неизвестное состояние — отказ до сети; 500 от OnCall — ``BackendError``."""
        from mcpg.clients.transport import HttpResponse
        from mcpg.core.errors import BackendError
        from mcpg.tools._util import ToolError

        ctx, opener = self._ctx(lambda req: HttpResponse(
            200, {}, b'{"jsonData":{"onCallApiUrl":"http://on.test"}}', req.url))
        with self.assertRaises(ToolError) as err:
            self._call("update_alert_group", {"alertGroupId": "1", "state": "done"}, ctx)
        self.assertIn("unsupported alert group state", str(err.exception))
        self.assertEqual([r for r in opener.requests if "/api/v1/" in r.url], [],
                         "неизвестное состояние отсекается до запроса в OnCall")

        seen: dict = {}
        ctx2, _ = self._ctx(self._oncall_responder(seen, {}, status=500))
        with self.assertRaises(BackendError) as err2:
            self._call("list_oncall_teams", {}, ctx2)
        self.assertIn("returned status 500", str(err2.exception))

    # --- agento11y ----------------------------------------------------------
    @staticmethod
    def _o11y_responder(seen: dict, data: dict, status: int = 200):
        from mcpg.clients.transport import HttpResponse

        prefix = "/api/plugins/grafana-agento11y-app/resources"

        def responder(req):
            seen.setdefault("calls", []).append(
                {"method": req.method, "url": req.url, "body": req.body})
            if status != 200:
                return HttpResponse(status, {}, b'{"error":"boom"}', req.url)
            path = req.url.split(prefix, 1)[-1]
            base = path.split("?", 1)[0]
            for marker in sorted(data, key=len, reverse=True):
                if marker == base:
                    payload = data[marker]
                    if payload is None:
                        return HttpResponse(204, {}, b"", req.url)
                    return HttpResponse(200, {}, json.dumps(payload).encode(), req.url)
            return HttpResponse(404, {}, b"404 page not found", req.url)

        return responder

    def test_s4i_agento11y_conversations_list_and_search(self):
        """Разговоры: ``GET /query/conversations`` с ``limit``; ``search`` — POST с телом."""
        seen: dict = {}
        data = {"/query/conversations": {"items": [{"id": "c1"}], "next_cursor": "n1"},
                "/query/conversations/search": {"items": [{"id": "c2"}]},
                "/query/conversations/c%201": {"id": "c 1", "agent": "a"}}
        ctx, _ = self._ctx(self._o11y_responder(seen, data))

        out = self._json_env(self._call("agento11y_manage_conversations",
                                        {"operation": "list"}, ctx))
        self.assertEqual(seen["calls"][-1]["method"], "GET")
        self.assertTrue(seen["calls"][-1]["url"].endswith(
            "/api/plugins/grafana-agento11y-app/resources/query/conversations?limit=50"),
            f"limit по умолчанию 50 (Go): {seen['calls'][-1]['url']}")
        self.assertEqual(out["next_cursor"], "n1", "курсор отдаётся как есть")

        self._json_env(self._call("agento11y_manage_conversations",
                                  {"operation": "list", "limit": 10, "cursor": "abc"}, ctx))
        self.assertIn("limit=10", seen["calls"][-1]["url"])
        self.assertIn("cursor=abc", seen["calls"][-1]["url"])

        self._json_env(self._call("agento11y_manage_conversations", {"operation": "search"},
                                  ctx))
        body = json.loads(seen["calls"][-1]["body"])
        self.assertEqual(seen["calls"][-1]["method"], "POST")
        self.assertIn("/query/conversations/search", seen["calls"][-1]["url"])
        self.assertEqual(body["page_size"], 50)
        self.assertTrue(body["time_range"]["from"].endswith("Z"))
        self.assertNotIn("cursor", body)

        self._json_env(self._call("agento11y_manage_conversations", {"operation": "get",
                                                                    "conversation_id": "c 1"},
                                  ctx))
        self.assertTrue(seen["calls"][-1]["url"].endswith("/query/conversations/c%201"),
                        "id разговора экранируется")

    def test_s4i_agento11y_cursor_requires_absolute_time(self):
        """С курсором относительное время отвергается (текст Go), без курсора — умолчания."""
        from mcpg.clients.transport import HttpResponse
        from mcpg.tools._util import ToolError

        ctx, opener = self._ctx(lambda req: HttpResponse(200, {}, b"{}", req.url))
        with self.assertRaises(ToolError) as err:
            self._call("agento11y_manage_conversations",
                       {"operation": "search", "cursor": "n1", "start_time": "now-24h",
                        "end_time": "now"}, ctx)
        self.assertIn("requires repeating", str(err.exception))
        self.assertIn("start_time", str(err.exception))
        # отсутствие границ при курсоре — не дрейф: запрос уходит (границы не переданы)
        self._json_env(self._call("agento11y_manage_conversations",
                                  {"operation": "search", "cursor": "n1"}, ctx))
        self.assertEqual(len(opener.requests), 1,
                         "абсолютный случай уходит в сеть, относительный — отсекается")

    def test_s4i_agento11y_generations_and_evaluators(self):
        """Генерации: ``get``/``scores``; оцениватели: каталог и отказ на write."""
        from mcpg.tools._util import ToolError

        seen: dict = {}
        data = {"/query/generations/g1": {"id": "g1"},
                "/query/generations/g1/scores": {"items": [{"score_key": "s"}]},
                "/eval/evaluators": {"items": [{"id": "e1"}]},
                "/eval/evaluators/e1": {"id": "e1", "name": "Latency"},
                "/eval/templates": {"items": []},
                "/eval/judge/providers": {"providers": ["openai"]}}
        ctx, _ = self._ctx(self._o11y_responder(seen, data))

        out = self._json_env(self._call("agento11y_manage_generations",
                                        {"operation": "get", "generation_id": "g1"}, ctx))
        self.assertEqual(out["id"], "g1")
        self.assertTrue(seen["calls"][-1]["url"].endswith("/query/generations/g1"))
        scores = self._json_env(self._call("agento11y_manage_generations",
                                           {"operation": "scores", "generation_id": "g1",
                                            "limit": 5}, ctx))
        self.assertIn("/query/generations/g1/scores?limit=5", seen["calls"][-1]["url"])
        self.assertEqual(scores["items"], [{"score_key": "s"}])

        evs = self._json_env(self._call("agento11y_manage_evaluators",
                                        {"operation": "list_evaluators"}, ctx))
        self.assertIn("/eval/evaluators?limit=50", seen["calls"][-1]["url"])
        self.assertEqual(evs["items"][0]["id"], "e1")
        one = self._json_env(self._call("agento11y_manage_evaluators",
                                        {"operation": "get_evaluator",
                                         "evaluator_id": "e1"}, ctx))
        self.assertEqual(one["name"], "Latency")
        self._json_env(self._call("agento11y_manage_evaluators",
                                  {"operation": "list_templates", "scope": "system"}, ctx))
        self.assertIn("scope=system", seen["calls"][-1]["url"])
        self._json_env(self._call("agento11y_manage_evaluators",
                                  {"operation": "list_judge_providers"}, ctx))
        self.assertTrue(seen["calls"][-1]["url"].endswith("/eval/judge/providers"))

        before = len(seen["calls"])
        for op in ("upsert_evaluator", "delete_evaluator", "fork_template", "test_evaluator"):
            with self.assertRaises(ToolError) as err:
                self._call("agento11y_manage_evaluators", {"operation": op}, ctx)
            self.assertIn("не реализована в порте", str(err.exception),
                          "write-операция обязана отказать явно, а не тихо")
        self.assertEqual(len(seen["calls"]), before, "write-операции не ходят в сеть")

    def test_s4i_agento11y_eval_rules_collections_experiments_suites(self):
        """Правила/guard-ы, коллекции, эксперименты (теги-повторы), наборы тестов."""
        seen: dict = {}
        data = {"/eval/rules": {"items": [{"id": "r1"}]},
                "/eval/rules/r1": {"id": "r1"},
                "/eval/hook-rules": {"items": [{"id": "h1"}]},
                "/eval/hook-rules/h1": {"id": "h1"},
                "/eval/saved-conversations": {"items": [{"id": "s1"}]},
                "/eval/saved-conversations/s1": None,
                "/eval/saved-conversations/s1/collections": {"items": [{"id": "col1"}]},
                "/eval/collections": {"items": [{"id": "col1"}]},
                "/eval/collections/col1": {"id": "col1", "name": "reg"},
                "/eval/collections/col1/members": {"items": [{"id": "s1"}]},
                "/eval/experiments": {"items": [{"id": "x1"}]},
                "/eval/experiments/x1": {"id": "x1"},
                "/eval/experiments/x1/report": {"rows": [{"a": 1}, {"a": 2}]},
                "/eval/experiments/x1/trials": {"items": [{"id": "t1"}]},
                "/eval/experiment-facets": {"status": {"done": 2}},
                "/eval/test-case-trials/t1": {"id": "t1"},
                "/eval/test-case-trials/t1/scores": {"items": []},
                "/eval/test-case-trials/t1/artifacts": {"items": [{"id": "a1"}]},
                "/eval/test-suites": {"items": [{"id": "su1"}]},
                "/eval/test-suites/su1": {"id": "su1", "version": "1"},
                "/eval/test-suites/su1/versions/1/test-cases": {"items": [{"id": "tc1"}]},
                "/eval/test-suites/su1/versions/1/test-cases/tc1": {"id": "tc1"}}
        ctx, _ = self._ctx(self._o11y_responder(seen, data))

        self._json_env(self._call("agento11y_manage_eval_rules",
                                  {"operation": "list_guards"}, ctx))
        self.assertIn("/eval/hook-rules?limit=50", seen["calls"][-1]["url"],
                      "guard-ы живут в /eval/hook-rules")
        self._json_env(self._call("agento11y_manage_eval_rules",
                                  {"operation": "get_rule", "rule_id": "r1"}, ctx))
        self.assertTrue(seen["calls"][-1]["url"].endswith("/eval/rules/r1"))

        # сохранённый разговор: 204 → пустое тело, не ошибка разбора
        saved = self._json_env(self._call("agento11y_manage_eval_collections",
                                          {"operation": "get_saved_conversation",
                                           "saved_id": "s1"}, ctx))
        self.assertIsNone(saved, "204 No Content → null (нулевое значение в Go)")
        self._json_env(self._call("agento11y_manage_eval_collections",
                                  {"operation": "list_collection_members",
                                   "collection_id": "col1", "limit": 2}, ctx))
        self.assertIn("/eval/collections/col1/members?limit=2", seen["calls"][-1]["url"])

        exp = self._json_env(self._call("agento11y_manage_experiments",
                                        {"operation": "list", "status": "completed",
                                         "from": "2026-10-01T00:00:00Z",
                                         "to": "2026-10-02T00:00:00Z"}, ctx))
        self.assertEqual(exp["items"][0]["id"], "x1")
        url = seen["calls"][-1]["url"]
        self.assertIn("status=completed", url)
        self.assertIn("from=2026-10-01", url)
        self.assertIn("limit=50", url)

        # повторяющийся tag: два значения в запросе (Go query.Add)
        self._json_env(self._call("agento11y_manage_experiments",
                                  {"operation": "list", "tag": ["a", "b"]}, ctx))
        self.assertIn("tag=a", seen["calls"][-1]["url"])
        self.assertIn("tag=b", seen["calls"][-1]["url"])

        report = self._json_env(self._call("agento11y_manage_experiments",
                                           {"operation": "get_report",
                                            "experiment_id": "x1", "row_limit": 1}, ctx))
        self.assertEqual(report, {"rows": [{"a": 1}, {"a": 2}]},
                         "get_report отдаёт отчёт как есть (обрезка row_limit не реализована)")
        self._json_env(self._call("agento11y_manage_experiments",
                                  {"operation": "list_trial_artifacts", "trial_id": "t1"}, ctx))
        self.assertTrue(seen["calls"][-1]["url"].endswith(
            "/eval/test-case-trials/t1/artifacts?limit=50"))
        self._json_env(self._call("agento11y_manage_experiments",
                                  {"operation": "list_facets", "source": "eval"}, ctx))
        self.assertIn("/eval/experiment-facets?source=eval", seen["calls"][-1]["url"])

        cases = self._json_env(self._call("agento11y_manage_test_suites",
                                          {"operation": "list_test_cases", "suite_id": "su1",
                                           "version": "1"}, ctx))
        self.assertEqual(cases["items"][0]["id"], "tc1")
        self.assertIn("/eval/test-suites/su1/versions/1/test-cases?limit=50",
                      seen["calls"][-1]["url"])
        self._json_env(self._call("agento11y_manage_test_suites",
                                  {"operation": "get_test_case", "suite_id": "su1",
                                   "version": "1", "test_case_id": "tc1"}, ctx))
        self.assertTrue(seen["calls"][-1]["url"].endswith(
            "/eval/test-suites/su1/versions/1/test-cases/tc1"))

    def test_s4i_agento11y_required_args_and_backend_error(self):
        """Обязательные аргументы — до сети; 500 прокси → ``BackendError``."""
        from mcpg.clients.transport import HttpResponse
        from mcpg.core.errors import BackendError
        from mcpg.tools._util import ToolError

        ctx, opener = self._ctx(lambda req: None)
        with self.assertRaises(ToolError):
            self._call("agento11y_manage_generations", {"operation": "get"}, ctx)
        with self.assertRaises(ToolError) as err:
            self._call("agento11y_manage_experiments", {"operation": "list_nope"}, ctx)
        self.assertIn("unknown operation", str(err.exception))
        self.assertEqual(opener.requests, [], "аргументы проверяются до сети")

        seen: dict = {}
        ctx2, _ = self._ctx(self._o11y_responder(seen, {}, status=500))
        with self.assertRaises(BackendError) as err2:
            self._call("agento11y_manage_test_suites", {"operation": "list_suites"}, ctx2)
        self.assertIn("returned status 500", str(err2.exception))

    def test_s4i_agento11y_saved_conversation_404(self):
        """Сохранённый разговор: bare-404 прокси → текст Go ``saved conversation … not found``."""
        from mcpg.tools._util import ToolError

        seen: dict = {}
        ctx, _ = self._ctx(self._o11y_responder(seen, {}))
        with self.assertRaises(ToolError) as err:
            self._call("agento11y_manage_eval_collections",
                       {"operation": "get_saved_conversation", "saved_id": "zz"}, ctx)
        self.assertIn('saved conversation "zz" not found', str(err.exception))


# --- прогон ------------------------------------------------------------------


def run() -> dict:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite(
        [
            loader.loadTestsFromTestCase(ContractTests),
            loader.loadTestsFromTestCase(CoreTests),
            loader.loadTestsFromTestCase(ServerTests),
            loader.loadTestsFromTestCase(ClientsTests),
            loader.loadTestsFromTestCase(ImplementationManifestTests),
            loader.loadTestsFromTestCase(EmptySchemaMarkerTests),
            loader.loadTestsFromTestCase(ProfileVariantValidationTests),
            loader.loadTestsFromTestCase(OverwriteGuardTests),
            loader.loadTestsFromTestCase(SqlDomainTests),
            loader.loadTestsFromTestCase(UtilUnitTests),
            loader.loadTestsFromTestCase(Package2DomainTests),
            loader.loadTestsFromTestCase(Package1W4DomainTests),
            loader.loadTestsFromTestCase(ProfileBuildTests),
        ]
    )
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    failed = [str(t) for t, _ in result.failures + result.errors]
    checks = result.testsRun
    return {
        "checks_total": checks,
        "checks_passed": checks - len(failed),
        "failed": failed,
        "verdict": "PASS" if result.wasSuccessful() else "FAIL",
        "detail": stream.getvalue().splitlines()[-3:],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="selftest продукта mcpg")
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    res = run()
    if ns.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"selftest_product: {res['checks_passed']}/{res['checks_total']} {res['verdict']}")
        for f in res["failed"]:
            print("  FAIL", f)
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
