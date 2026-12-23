"""clients — HTTP-клиенты бэкендов. ЕДИНСТВЕННОЕ место сетевого ввода-вывода.

Сетевые импорты (``http.client``, ``socket``, ``requests``, ``urllib``, ``httpx``)
разрешены только в этом пакете (spec §3.4, критерий K3.5). Проверка —
``scripts/selftest_product.py``.

Уровни:
    transport.py  низкоуровневый транспорт на ``http.client``: сборка заголовков
                  (auth, org, TLS, redirect-guard), один HTTP-запрос;
    grafana.py    Grafana HTTP API (``/api/...``);
    prometheus.py datasource-proxy Prometheus (``/api/datasources/uid/<uid>/resources/api/v1``);
    loki.py       datasource-proxy Loki (приоритет proxy над resources — как в Go).
"""
from .grafana import GrafanaClient
from .loki import LokiClient
from .prometheus import PrometheusClient
from .transport import HttpTransport, HttpResponse, TransportError

__all__ = [
    "HttpTransport",
    "HttpResponse",
    "TransportError",
    "GrafanaClient",
    "PrometheusClient",
    "LokiClient",
]
