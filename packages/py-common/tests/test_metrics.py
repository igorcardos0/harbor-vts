from __future__ import annotations

from prometheus_client import REGISTRY

from harbor_common import metrics


def test_counters_are_read_at_scrape_time() -> None:
    stats = {"positions": 1}
    metrics.register_counters("harbor_test_events", "doc", lambda: stats)
    assert REGISTRY.get_sample_value("harbor_test_events_total", {"kind": "positions"}) == 1
    stats["positions"] = 5
    stats["dead_lettered"] = 2
    assert REGISTRY.get_sample_value("harbor_test_events_total", {"kind": "positions"}) == 5
    assert REGISTRY.get_sample_value("harbor_test_events_total", {"kind": "dead_lettered"}) == 2


def test_registering_the_same_name_again_replaces_the_collector() -> None:
    metrics.register_gauge("harbor_test_gauge", "doc", lambda: 1)
    metrics.register_gauge("harbor_test_gauge", "doc", lambda: 7)
    assert REGISTRY.get_sample_value("harbor_test_gauge") == 7


def test_a_busy_port_is_not_fatal(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def busy(port: int) -> None:
        raise OSError("address already in use")

    monkeypatch.setattr(metrics, "start_http_server", busy)
    assert metrics.serve_metrics("ingestor") is False


def test_can_be_switched_off(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    called = []
    monkeypatch.setattr(metrics, "start_http_server", lambda port: called.append(port))
    assert metrics.serve_metrics("processor", enabled=False) is False
    assert called == []
    assert metrics.serve_metrics("processor") is True
    assert called == [metrics.PORTS["processor"]]
