"""Input checks of run_read_only (ANT-106); refused before any connection."""

import math

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_query import (
    DEFAULT_STATEMENT_TIMEOUT_SECONDS,
    QueryTimeoutError,
    ReadOnlyQueryError,
    ReadOnlyViolationError,
    run_read_only,
)
from brutal_sql.errors import ProcessingError

NOWHERE = ConnectionSettings("127.0.0.1", 1, "no_database", "no_schema")


def test_the_default_statement_timeout_is_10_seconds() -> None:
    assert DEFAULT_STATEMENT_TIMEOUT_SECONDS == 10


def test_every_runner_error_is_a_processing_error() -> None:
    assert issubclass(ReadOnlyQueryError, ProcessingError)
    assert issubclass(ReadOnlyViolationError, ReadOnlyQueryError)
    assert issubclass(QueryTimeoutError, ReadOnlyQueryError)


@pytest.mark.parametrize("sql", ["", "  ", None, 1])
def test_refuses_sql_that_is_not_text(sql: object) -> None:
    with pytest.raises(ReadOnlyQueryError, match="sql must be a non-empty string"):
        run_read_only(NOWHERE, sql)


@pytest.mark.parametrize("parameters", [[1], "value1", 3])
def test_refuses_parameters_that_are_not_a_mapping(parameters: object) -> None:
    with pytest.raises(ReadOnlyQueryError, match="parameters must be a mapping"):
        run_read_only(NOWHERE, "SELECT 1", parameters)


@pytest.mark.parametrize("timeout", [0, -1, math.nan, math.inf, True, "10", None])
def test_refuses_a_timeout_that_is_not_a_positive_number(timeout: object) -> None:
    with pytest.raises(
        ReadOnlyQueryError, match="timeout_seconds must be a positive number"
    ):
        run_read_only(NOWHERE, "SELECT 1", timeout_seconds=timeout)


@pytest.mark.parametrize("row_limit", [0, -1, 1.5, True, "5"])
def test_refuses_a_row_limit_that_is_not_a_positive_int(row_limit: object) -> None:
    with pytest.raises(ReadOnlyQueryError, match="row_limit must be an int"):
        run_read_only(NOWHERE, "SELECT 1", row_limit=row_limit)


def test_refuses_settings_that_are_not_connection_settings() -> None:
    with pytest.raises(ProcessingError, match="ConnectionSettings"):
        run_read_only("postgresql://somewhere", "SELECT 1")
