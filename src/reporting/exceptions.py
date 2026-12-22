"""Exception hierarchy for the reporting engine.

Messages carried by these exceptions are written to logs and to the audit table, so they
must describe *what* failed (file names, column names, row positions, counts) and never
include source values.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .validation import ValidationReport


class ReportingError(Exception):
    """Base class for every error raised deliberately by the engine."""


class ConfigurationError(ReportingError, ValueError):
    """Invalid settings, arguments or path combinations."""


class SourceError(ReportingError):
    """A source file or directory is missing, unreadable or of an unsupported type."""


class DataQualityError(ReportingError, ValueError):
    """A batch failed validation and was rejected as a whole.

    ``report`` holds the per-rule breakdown (columns, counts and example row numbers).
    """

    def __init__(self, message: str, report: "ValidationReport | None" = None) -> None:
        super().__init__(message)
        self.report = report


class StorageError(ReportingError):
    """The warehouse could not be opened, migrated or read."""


class ReportError(ReportingError):
    """The Excel report could not be generated or replaced."""
