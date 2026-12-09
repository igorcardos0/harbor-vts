"""Prometheus metrics, shared by every service.

Most numbers already exist as plain counters on the services (`Processor.stats`, the producer's
`delivered`...). Instead of sprinkling `.inc()` calls through the hot paths, those counters are
exposed by *collectors* that read them when Prometheus scrapes. The code that does the work does
not change, and a metric can never drift from the number the service logs.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from prometheus_client import REGISTRY, start_http_server
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector

from harbor_common.log import get_logger

log = get_logger("harbor_common.metrics")

#: One port per service, so all of them run on one machine (`make up` + the Makefile targets).
PORTS = {"ingestor": 9101, "processor": 9102, "alert-engine": 9103}

_registered: dict[str, Collector] = {}


class _Counters(Collector):
    def __init__(self, name: str, doc: str, read: Callable[[], Mapping[str, int]], label: str):
        self._name, self._doc, self._read, self._label = name, doc, read, label

    def collect(self) -> Iterable[Metric]:
        family = CounterMetricFamily(self._name, self._doc, labels=[self._label])
        for key, value in sorted(self._read().items()):
            family.add_metric([key], value)
        yield family


class _Gauge(Collector):
    def __init__(self, name: str, doc: str, read: Callable[[], float]):
        self._name, self._doc, self._read = name, doc, read

    def collect(self) -> Iterable[Metric]:
        family = GaugeMetricFamily(self._name, self._doc)
        family.add_metric([], float(self._read()))
        yield family


def _register(name: str, collector: Collector) -> None:
    """Register by name; a second registration replaces the first.

    A new `Processor` (tests create many in one process, a restart creates one) must take over the
    metric, not fail with "duplicated timeseries".
    """
    old = _registered.pop(name, None)
    if old is not None:
        REGISTRY.unregister(old)
    REGISTRY.register(collector)
    _registered[name] = collector


def register_counters(
    name: str, doc: str, read: Callable[[], Mapping[str, int]], label: str = "kind"
) -> None:
    """Expose a dict of monotonic counters as `<name>_total{<label>="key"}`."""
    _register(name, _Counters(name, doc, read, label))


def register_gauge(name: str, doc: str, read: Callable[[], float]) -> None:
    _register(name, _Gauge(name, doc, read))


def serve_metrics(service: str, *, enabled: bool = True) -> bool:
    """Open `/metrics` on the service's port. A busy port is logged, never fatal."""
    if not enabled:
        return False
    port = PORTS[service]
    try:
        start_http_server(port)
    except OSError as exc:
        log.warning("metrics_port_unavailable", port=port, error=str(exc))
        return False
    log.info("metrics_listening", port=port)
    return True
