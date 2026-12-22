"""Runtime settings and shared defaults, overridable through ``REPORTING_*`` variables."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Self

from .exceptions import ConfigurationError

DEFAULT_DATABASE: Final = Path("output/warehouse.db")
DEFAULT_REPORT: Final = Path("output/report.xlsx")
DEFAULT_LOG_LEVEL: Final = "INFO"
DEFAULT_LOG_FORMAT: Final = "text"
DEFAULT_EXCEPTION_THRESHOLD: Final = 0.30
DEFAULT_MIN_BASE: Final = 1.0
DEFAULT_MAX_ERROR_EXAMPLES: Final = 5

LOG_LEVELS: Final = ("DEBUG", "INFO", "WARNING", "ERROR")
LOG_FORMATS: Final = ("text", "json")

ENV_DATABASE: Final = "REPORTING_DB"
ENV_REPORT: Final = "REPORTING_REPORT"
ENV_LOG_LEVEL: Final = "REPORTING_LOG_LEVEL"
ENV_LOG_FORMAT: Final = "REPORTING_LOG_FORMAT"
ENV_EXCEPTION_THRESHOLD: Final = "REPORTING_EXCEPTION_THRESHOLD"
ENV_MAX_ERROR_EXAMPLES: Final = "REPORTING_MAX_ERROR_EXAMPLES"


@dataclass(frozen=True)
class Settings:
    """Runtime settings; CLI flags take precedence over these values."""

    database: Path = DEFAULT_DATABASE
    report: Path = DEFAULT_REPORT
    log_level: str = DEFAULT_LOG_LEVEL
    log_format: str = DEFAULT_LOG_FORMAT
    exception_threshold: float = DEFAULT_EXCEPTION_THRESHOLD
    max_error_examples: int = DEFAULT_MAX_ERROR_EXAMPLES

    def __post_init__(self) -> None:
        if self.log_level not in LOG_LEVELS:
            raise ConfigurationError(f"log level must be one of {', '.join(LOG_LEVELS)}")
        if self.log_format not in LOG_FORMATS:
            raise ConfigurationError(f"log format must be one of {', '.join(LOG_FORMATS)}")
        if self.exception_threshold <= 0:
            raise ConfigurationError("exception threshold must be positive")
        if self.max_error_examples < 1:
            raise ConfigurationError("max error examples must be at least 1")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Self:
        """Build settings from ``environ`` (defaults to ``os.environ``)."""
        env: Mapping[str, str] = os.environ if environ is None else environ
        threshold = _env_float(env, ENV_EXCEPTION_THRESHOLD, DEFAULT_EXCEPTION_THRESHOLD)
        max_examples = _env_int(env, ENV_MAX_ERROR_EXAMPLES, DEFAULT_MAX_ERROR_EXAMPLES)
        return cls(
            database=Path(env.get(ENV_DATABASE, str(DEFAULT_DATABASE))),
            report=Path(env.get(ENV_REPORT, str(DEFAULT_REPORT))),
            log_level=env.get(ENV_LOG_LEVEL, DEFAULT_LOG_LEVEL).upper(),
            log_format=env.get(ENV_LOG_FORMAT, DEFAULT_LOG_FORMAT).lower(),
            exception_threshold=threshold,
            max_error_examples=max_examples,
        )


def _env_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a number") from exc


def _env_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer") from exc
