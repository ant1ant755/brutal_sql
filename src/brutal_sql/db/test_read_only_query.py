"""Input checks of run_read_only (ANT-106); refused before any connection."""

import math

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_query import (
    DEFAULT_STATEMENT_TIMEOUT_SECONDS,
    QueryRows,
    QueryTimeoutError,
    ReadOnlyQueryError,
    ReadOnlyViolationError,
    RefusedStatementError,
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


@pytest.mark.parametrize(
    "timeout", [0, -1, 0.0009, math.nan, math.inf, True, "10", None]
)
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


@pytest.mark.parametrize("role", ["", "  ", 5, b"reader"])
def test_refuses_a_role_that_is_not_text(role: object) -> None:
    with pytest.raises(ReadOnlyQueryError, match="role must be a non-empty string"):
        run_read_only(NOWHERE, "SELECT 1", role=role)


@pytest.mark.parametrize(
    "sql",
    [
        "COPY (SELECT 1) TO PROGRAM 'touch /tmp/ant106_never'",
        "COPY (SELECT 1) TO '/tmp/ant106_never.csv'",
        "/* x */ COPY (SELECT 1) TO PROGRAM 'touch /tmp/ant106_never'",
        "SELECT 1; DELETE FROM joins_shop.complaints",
    ],
)
def test_a_refused_statement_never_reaches_a_connection(sql: str) -> None:
    """NOWHERE cannot be reached: a connection attempt would fail differently."""
    with pytest.raises(RefusedStatementError):
        run_read_only(NOWHERE, sql)


def test_rows_are_not_truncated_by_default() -> None:
    assert QueryRows(("id",), ((1,),)).truncated is False


@pytest.mark.parametrize(
    "parameters",
    [{"a'": 1}, {'a"': 1}, {"1a": 1}, {"a b": 1}, {"": 1}, {1: 1}, {"a)s": 1}],
)
def test_refuses_parameter_names_that_are_not_plain_identifiers(
    parameters: dict,
) -> None:
    with pytest.raises(ReadOnlyQueryError, match="parameter names must be plain"):
        run_read_only(NOWHERE, "SELECT 1", parameters)


@pytest.mark.parametrize("sql", ["SELECT %(a')s", "SELECT 5 % 2", "SELECT %(a)d"])
def test_a_stray_percent_is_refused_before_any_connection(sql: str) -> None:
    with pytest.raises(RefusedStatementError, match="placeholders"):
        run_read_only(NOWHERE, sql)
