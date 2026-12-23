"""TLS-настройки клиентов — порт части ``mcpgrafana.go`` (TLS) и ``tls_test.go``.

Конструирует ``ssl.SSLContext``; сетевых запросов не делает (сеть — в clients/).
``skip_verify`` допустим только для тестовых стендов и трактуется как явный
риск: в лог попадает предупреждение.
"""
from __future__ import annotations

import os
import ssl
import warnings
from dataclasses import dataclass

from .config import Config
from .errors import ConfigError


@dataclass
class TLSSettings:
    skip_verify: bool = False
    ca_file: str = ""

    @classmethod
    def from_config(cls, cfg: Config) -> "TLSSettings":
        return cls(skip_verify=cfg.tls_skip_verify, ca_file=cfg.tls_ca_file)

    def context(self) -> ssl.SSLContext:
        """Построить SSLContext по настройкам."""
        if self.skip_verify:
            warnings.warn(
                "TLS-проверка отключена (GRAFANA_TLS_SKIP_VERIFY): только для тестовых стендов",
                stacklevel=2,
            )
        ctx = ssl.create_default_context(cafile=None)
        if self.skip_verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        if self.ca_file:
            if not os.path.exists(self.ca_file):
                raise ConfigError(f"CA-файл не найден: {self.ca_file}")
            ctx.load_verify_locations(cafile=self.ca_file)
        return ctx

    def describe(self) -> dict[str, object]:
        return {"skip_verify": self.skip_verify, "ca_file": bool(self.ca_file)}
