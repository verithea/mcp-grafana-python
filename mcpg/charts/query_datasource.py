"""Внутренний query_datasource для render_grafana_app (issue #37, PR-4).

Реализация перенесена в домен ``mcpg.tools.new_datasource_values`` (0.2/#49);
здесь — совместимость импорта для App-пути.
"""
from ..tools.new_datasource_values import query_datasource

__all__ = ["query_datasource"]
