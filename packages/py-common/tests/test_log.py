import json
import logging

import pytest
import structlog

from harbor_common.log import bind_correlation_id, configure_logging, get_logger


@pytest.fixture(autouse=True)
def _reset() -> None:
    structlog.contextvars.clear_contextvars()


def _lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def test_logs_are_json_with_service_level_and_timestamp(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("ingestor", "INFO")
    get_logger("test").info("vessel_published", mmsi=710000001)

    (line,) = _lines(capsys)
    assert line["event"] == "vessel_published"
    assert line["mmsi"] == 710000001
    assert line["service"] == "ingestor"
    assert line["level"] == "info"
    assert str(line["timestamp"]).endswith("Z")


def test_correlation_id_is_attached_to_every_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("ingestor", "INFO")
    cid = bind_correlation_id()
    log = get_logger("test")
    log.info("first")
    log.info("second")

    lines = _lines(capsys)
    assert [line["correlation_id"] for line in lines] == [cid, cid]


def test_level_filters_lower_severities(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("ingestor", "WARNING")
    log = get_logger("test")
    log.info("hidden")
    log.warning("shown")

    assert [line["event"] for line in _lines(capsys)] == ["shown"]


def test_third_party_stdlib_logs_are_rendered_as_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("ingestor", "INFO")
    logging.getLogger("aiokafka").warning("coordinator lost")

    (line,) = _lines(capsys)
    assert line["event"] == "coordinator lost"
    assert line["logger"] == "aiokafka"
    assert line["service"] == "ingestor"


def test_exceptions_are_serialised_in_the_json_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("ingestor", "INFO")
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        get_logger("test").exception("failed")

    (line,) = _lines(capsys)
    assert "RuntimeError: boom" in str(line["exception"])


def test_unknown_level_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown log level"):
        configure_logging("ingestor", "LOUD")
