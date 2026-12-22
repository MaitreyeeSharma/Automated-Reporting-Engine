"""Settings parsing, logging setup and the exception hierarchy."""

import json
import logging
import sys
from pathlib import Path

import pytest

from reporting.config import DEFAULT_DATABASE, DEFAULT_EXCEPTION_THRESHOLD, Settings
from reporting.exceptions import (
    ConfigurationError,
    DataQualityError,
    ReportError,
    ReportingError,
    SourceError,
    StorageError,
)
from reporting.logging_config import PACKAGE_LOGGER, JsonFormatter, configure_logging


def test_defaults_without_environment() -> None:
    settings = Settings.from_env({})
    assert settings.database == DEFAULT_DATABASE
    assert settings.exception_threshold == DEFAULT_EXCEPTION_THRESHOLD
    assert settings.log_format == "text"


def test_environment_overrides() -> None:
    env = {
        "REPORTING_DB": "/data/warehouse.db",
        "REPORTING_REPORT": "/data/report.xlsx",
        "REPORTING_LOG_LEVEL": "debug",
        "REPORTING_LOG_FORMAT": "JSON",
        "REPORTING_EXCEPTION_THRESHOLD": "0.5",
        "REPORTING_MAX_ERROR_EXAMPLES": "3",
    }
    settings = Settings.from_env(env)
    assert settings.database == Path("/data/warehouse.db")
    assert settings.report == Path("/data/report.xlsx")
    assert settings.log_level == "DEBUG"
    assert settings.log_format == "json"
    assert settings.exception_threshold == 0.5
    assert settings.max_error_examples == 3


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REPORTING_EXCEPTION_THRESHOLD", "high"),
        ("REPORTING_EXCEPTION_THRESHOLD", "0"),
        ("REPORTING_MAX_ERROR_EXAMPLES", "2.5"),
        ("REPORTING_MAX_ERROR_EXAMPLES", "0"),
        ("REPORTING_LOG_LEVEL", "verbose"),
        ("REPORTING_LOG_FORMAT", "xml"),
    ],
)
def test_invalid_environment_values_are_rejected(name: str, value: str) -> None:
    with pytest.raises(ConfigurationError):
        Settings.from_env({name: value})


@pytest.mark.parametrize(
    "error",
    [ConfigurationError, SourceError, DataQualityError, StorageError, ReportError],
)
def test_engine_errors_share_a_base_class(error: type[Exception]) -> None:
    assert issubclass(error, ReportingError)


def test_json_formatter_emits_single_line_objects() -> None:
    record = logging.LogRecord("reporting.test", logging.INFO, __file__, 1, "rows=%d", (3,), None)
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "rows=3"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "reporting.test"


def test_json_formatter_includes_exceptions() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        exc_info = sys.exc_info()
    record = logging.LogRecord("reporting", logging.ERROR, __file__, 1, "failed", (), exc_info)
    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError" in payload["exception"]


@pytest.mark.parametrize("log_format", ["text", "json"])
def test_configure_logging_is_idempotent(log_format: str) -> None:
    configure_logging("debug", log_format)
    configure_logging("debug", log_format)
    package_logger = logging.getLogger(PACKAGE_LOGGER)
    assert len(package_logger.handlers) == 1
    assert package_logger.level == logging.DEBUG
