"""Run one generated statement read only, with a statement timeout (M5.15).

Generated SQL must never change data. run_read_only opens a transaction and
makes it read only before anything else runs, sets a statement timeout for
that transaction only, then sends the statement as it is, as a prepared
statement. Postgres refuses to prepare a string holding several statements,
so "...; COMMIT; DELETE ..." never runs. The transaction is always rolled
back. Values are bound parameters (%(name)s); they are never written into
the SQL, and no message repeats them.

Errors are ProcessingErrors that name the database only by host, port and
name: ReadOnlyViolationError when the statement tried to change data,
QueryTimeoutError when it ran past the timeout, ReadOnlyQueryError for any
other failure (driver text masked).
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from numbers import Real

import psycopg
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.db.postgres_fetcher import create_database_engine
from brutal_sql.errors import ProcessingError, SanitizedDriverError

DEFAULT_STATEMENT_TIMEOUT_SECONDS = 10.0
"""How long a generated statement may run before Postgres stops it."""
DEFAULT_ROW_LIMIT = 1000
"""The most rows run_read_only reads back."""
READ_ONLY_VIOLATION = "25006"
QUERY_CANCELED = "57014"
SET_TIMEOUT = "SELECT set_config('statement_timeout', %(timeout_ms)s, true)"


class ReadOnlyQueryError(ProcessingError):
    """A read-only statement failed; the message names no credentials."""


class ReadOnlyViolationError(ReadOnlyQueryError):
    """The statement tried to change data in the read-only transaction."""


class QueryTimeoutError(ReadOnlyQueryError):
    """The statement ran past the statement timeout and was stopped."""


@dataclass(frozen=True)
class QueryRows:
    """The column names and the rows (at most the row limit) of a statement."""

    columns: tuple[str, ...]
    rows: tuple[tuple, ...]


def run_read_only(
    settings: ConnectionSettings,
    sql: str,
    parameters: Mapping[str, object] | None = None,
    *,
    timeout_seconds: float = DEFAULT_STATEMENT_TIMEOUT_SECONDS,
    row_limit: int = DEFAULT_ROW_LIMIT,
) -> QueryRows:
    """Run one statement in a read-only transaction and return its first rows.

    parameters are bound to the %(name)s placeholders of sql. Raises
    ReadOnlyQueryError for bad input (sql not non-blank text, parameters
    not a mapping, timeout_seconds not a positive number, row_limit not an
    int of at least 1), and for a failed run; ReadOnlyViolationError if the
    statement writes; QueryTimeoutError if it runs past timeout_seconds.
    """
    checked = _checked_parameters(sql, parameters, timeout_seconds, row_limit)
    engine = create_database_engine(settings)
    try:
        with engine.connect() as connection:
            driver = connection.connection.driver_connection
            try:
                return _run(driver, sql, checked, timeout_seconds, row_limit)
            finally:
                driver.rollback()
    except psycopg.Error as error:
        failure = _driver_error(error, settings, timeout_seconds, checked)
        raise failure from SanitizedDriverError(str(failure))
    except SQLAlchemyError as error:
        failure = _connect_error(error, settings)
        raise failure from SanitizedDriverError(str(failure))
    finally:
        engine.dispose()


def _run(
    driver: psycopg.Connection,
    sql: str,
    parameters: dict[str, object],
    timeout_seconds: float,
    row_limit: int,
) -> QueryRows:
    """Make the transaction read only, set the timeout, run sql once."""
    timeout_ms = str(max(1, round(timeout_seconds * 1000)))
    with driver.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute(SET_TIMEOUT, {"timeout_ms": timeout_ms})
        cursor.execute(sql, parameters or None, prepare=True)
        if cursor.description is None:
            return QueryRows((), ())
        columns = tuple(column.name for column in cursor.description)
        return QueryRows(
            columns, tuple(tuple(row) for row in cursor.fetchmany(row_limit))
        )


def _driver_error(
    error: psycopg.Error,
    settings: ConnectionSettings,
    timeout_seconds: float,
    parameters: dict[str, object],
) -> ReadOnlyQueryError:
    """Return the error to raise for a driver error; values never repeated."""
    where = settings.describe_database()
    if error.sqlstate == READ_ONLY_VIOLATION:
        return ReadOnlyViolationError(
            f"the query on {where} tried to change data; generated SQL only "
            "runs in a read-only transaction"
        )
    if error.sqlstate == QUERY_CANCELED:
        return QueryTimeoutError(
            f"the query on {where} was stopped after the "
            f"{timeout_seconds:g} s statement timeout"
        )
    detail = f"{type(error).__name__} (SQLSTATE {error.sqlstate})"
    if not parameters:
        detail += ": " + mask_credentials(str(error), settings)
    return ReadOnlyQueryError(f"the query on {where} failed: {detail}")


def _connect_error(
    error: SQLAlchemyError, settings: ConnectionSettings
) -> ReadOnlyQueryError:
    """Return the error to raise when the database cannot be reached."""
    detail = mask_credentials(str(error), settings)
    message = f"running a query on {settings.describe_database()} failed: {detail}"
    return ReadOnlyQueryError(message)


def _checked_parameters(
    sql: object, parameters: object, timeout_seconds: object, row_limit: object
) -> dict[str, object]:
    """Return parameters as a dict after checking every input."""
    if not isinstance(sql, str) or not sql.strip():
        raise ReadOnlyQueryError("sql must be a non-empty string")
    if parameters is not None and not isinstance(parameters, Mapping):
        raise ReadOnlyQueryError("parameters must be a mapping of names to values")
    is_number = isinstance(timeout_seconds, Real) and not isinstance(
        timeout_seconds, bool
    )
    if not is_number or not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ReadOnlyQueryError("timeout_seconds must be a positive number")
    if type(row_limit) is not int or row_limit < 1:
        raise ReadOnlyQueryError("row_limit must be an int of at least 1")
    return dict(parameters or {})
