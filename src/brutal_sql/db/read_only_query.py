"""Run one generated statement read only, with a statement timeout (M5.15).

Generated SQL must never change data. run_read_only takes three steps:

1. The statement is read before anything is sent (statement_guard.py): it
   must be one SELECT, WITH, VALUES or TABLE statement with no INSERT,
   UPDATE, DELETE, MERGE, INTO, COPY or TRUNCATE. A read-only transaction
   alone would let COPY ... TO PROGRAM through.
2. The transaction is made read only before anything else runs and gets a
   statement timeout for that transaction only. A read-only transaction
   does not stop superuser functions (pg_read_file, lo_export, ...).

   When a role is given (BRUTAL_SQL_READ_ONLY_ROLE, see environment.py),
   the statement runs after SET LOCAL ROLE. This is an extra layer, not a
   protection: a statement can switch back to the login user (e.g.
   set_config('role', ...)), so while POSTGRES_USER is a superuser it can
   still escape. The real fix is to connect as a least-privilege database
   user: flow/run_answer.py runs answers that way (ANT-125).
3. The statement runs through a server-side cursor, so at most
   row_limit + 1 rows ever leave the server. The transaction is always
   rolled back.

Values are bound parameters (%(name)s); they are never written into the
SQL, and no message repeats them. Errors are ProcessingErrors that name the
database only by host, port and name: RefusedStatementError (never sent)
and ReadOnlyViolationError when the statement would change data,
QueryTimeoutError when it ran past the timeout, ReadOnlyQueryError for any
other failure.
"""

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from numbers import Real

import psycopg
from psycopg import sql as psycopg_sql
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.credential_masking import mask_credentials
from brutal_sql.db.postgres_fetcher import create_database_engine
from brutal_sql.db.read_only_errors import (
    QueryTimeoutError,
    ReadOnlyQueryError,
    ReadOnlyViolationError,
    RefusedStatementError,
)
from brutal_sql.db.statement_guard import (
    PLACEHOLDER_NAME,
    require_read_only_statement,
)
from brutal_sql.errors import SanitizedDriverError

logger = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_ROW_LIMIT",
    "DEFAULT_STATEMENT_TIMEOUT_SECONDS",
    "QueryRows",
    "QueryTimeoutError",
    "ReadOnlyQueryError",
    "ReadOnlyViolationError",
    "RefusedStatementError",
    "run_read_only",
]

DEFAULT_STATEMENT_TIMEOUT_SECONDS = 10.0
"""How long a generated statement may run before Postgres stops it."""
MIN_TIMEOUT_SECONDS = 0.001
"""Postgres counts the timeout in whole milliseconds."""
DEFAULT_ROW_LIMIT = 1000
"""The most rows run_read_only returns."""
READ_ONLY_VIOLATION = "25006"
QUERY_CANCELED = "57014"
SET_TIMEOUT = "SELECT set_config('statement_timeout', %(timeout_ms)s, true)"
CURSOR_NAME = "brutal_sql_read_only"


@dataclass(frozen=True)
class QueryRows:
    """The column names and the first rows of a statement.

    truncated is True when the statement had more than the row limit.
    """

    columns: tuple[str, ...]
    rows: tuple[tuple, ...]
    truncated: bool = False


def run_read_only(
    settings: ConnectionSettings,
    sql: str,
    parameters: Mapping[str, object] | None = None,
    *,
    timeout_seconds: float = DEFAULT_STATEMENT_TIMEOUT_SECONDS,
    row_limit: int = DEFAULT_ROW_LIMIT,
    role: str | None = None,
) -> QueryRows:
    """Run one read statement in a read-only transaction; return its first rows.

    parameters are bound to the %(name)s placeholders of sql. role, when
    given, is the database role the statement runs as (an extra layer
    only: a superuser login can switch back, see the module docstring and
    ANT-125). Raises
    ReadOnlyQueryError for bad input (sql not non-blank text, parameters
    not a mapping, timeout_seconds not a number of at least 0.001,
    row_limit not an int of at least 1, role not non-blank text) and for a
    failed run; RefusedStatementError, before anything is sent, if sql is
    not one plain read; ReadOnlyViolationError if it writes;
    QueryTimeoutError if it runs past timeout_seconds.
    """
    run = _Run(*_checked_input(sql, parameters, timeout_seconds, row_limit, role))
    require_read_only_statement(sql)
    engine = create_database_engine(settings)
    try:
        with engine.connect() as connection:
            return _run_and_roll_back(connection, run)
    except psycopg.Error as error:
        failure = _driver_error(error, settings, run)
        raise failure from SanitizedDriverError(str(failure))
    except SQLAlchemyError as error:
        failure = _connect_error(error, settings)
        raise failure from SanitizedDriverError(str(failure))
    finally:
        engine.dispose()


@dataclass(frozen=True)
class _Run:
    """One checked statement to run, and how."""

    sql: str
    parameters: dict[str, object]
    timeout_ms: int
    row_limit: int
    role: str | None


def _run_and_roll_back(connection: Connection, run: _Run) -> QueryRows:
    """Run the statement, then roll back; a failed run's error is kept."""
    driver = connection.connection.driver_connection
    try:
        rows = _run(driver, run)
    except psycopg.Error:
        _roll_back_or_drop(connection)
        raise
    driver.rollback()
    return rows


def _roll_back_or_drop(connection: Connection) -> None:
    """Roll back after a failure; if that fails too, drop the connection.

    The rollback error is logged (its type only) and not raised, so the
    statement's own error is the one the caller sees; the dropped
    connection ends the transaction on the server.
    """
    try:
        connection.connection.driver_connection.rollback()
    except psycopg.Error as error:
        logger.warning(
            "read-only runner: rollback failed (%s); the connection is dropped",
            type(error).__name__,
        )
        connection.invalidate()


def _run(driver: psycopg.Connection, run: _Run) -> QueryRows:
    """Make the transaction read only, set timeout and role, run sql once."""
    with driver.cursor() as setup:
        setup.execute("SET TRANSACTION READ ONLY")
        setup.execute(SET_TIMEOUT, {"timeout_ms": str(run.timeout_ms)})
        if run.role is not None:
            role = psycopg_sql.Identifier(run.role)
            setup.execute(psycopg_sql.SQL("SET LOCAL ROLE {}").format(role))
    with driver.cursor(name=CURSOR_NAME) as cursor:
        cursor.execute(run.sql, run.parameters or None)
        columns = tuple(column.name for column in cursor.description)
        rows = [tuple(row) for row in cursor.fetchmany(run.row_limit + 1)]
    truncated = len(rows) > run.row_limit
    return QueryRows(columns, tuple(rows[: run.row_limit]), truncated)


def _driver_error(
    error: psycopg.Error, settings: ConnectionSettings, run: _Run
) -> ReadOnlyQueryError:
    """Return the error to raise for a driver error; values never repeated."""
    where = settings.describe_database()
    primary = error.diag.message_primary or ""
    if error.sqlstate == READ_ONLY_VIOLATION:
        return ReadOnlyViolationError(
            f"the query on {where} tried to change data; generated SQL only "
            "runs in a read-only transaction"
        )
    if error.sqlstate == QUERY_CANCELED and "statement timeout" in primary:
        return QueryTimeoutError(
            f"the query on {where} was stopped after the "
            f"{run.timeout_ms / 1000:g} s statement timeout"
        )
    detail = f"{type(error).__name__} (SQLSTATE {error.sqlstate})"
    if primary and not run.parameters:
        detail += ": " + mask_credentials(primary, settings)
    return ReadOnlyQueryError(f"the query on {where} failed: {detail}")


def _connect_error(
    error: SQLAlchemyError, settings: ConnectionSettings
) -> ReadOnlyQueryError:
    """Return the error to raise when the database cannot be reached."""
    detail = mask_credentials(str(error), settings)
    message = f"running a query on {settings.describe_database()} failed: {detail}"
    return ReadOnlyQueryError(message)


def _require_parameters(parameters: object) -> None:
    """Raise ReadOnlyQueryError unless parameters is None or a mapping whose
    keys are all placeholder names ([A-Za-z_][A-Za-z0-9_]*)."""
    if parameters is None:
        return
    if not isinstance(parameters, Mapping):
        raise ReadOnlyQueryError("parameters must be a mapping of names to values")
    for key in parameters:
        if not isinstance(key, str) or not PLACEHOLDER_NAME.fullmatch(key):
            raise ReadOnlyQueryError("parameter names must be plain identifiers")


def _checked_input(
    sql: object,
    parameters: object,
    timeout_seconds: object,
    row_limit: object,
    role: object,
) -> tuple[str, dict[str, object], int, int, str | None]:
    """Return the _Run fields after checking every input."""
    if not isinstance(sql, str) or not sql.strip():
        raise ReadOnlyQueryError("sql must be a non-empty string")
    _require_parameters(parameters)
    is_number = isinstance(timeout_seconds, Real) and not isinstance(
        timeout_seconds, bool
    )
    if not is_number or not math.isfinite(timeout_seconds):
        raise ReadOnlyQueryError("timeout_seconds must be a positive number")
    if timeout_seconds < MIN_TIMEOUT_SECONDS:
        raise ReadOnlyQueryError("timeout_seconds must be a positive number >= 0.001")
    if type(row_limit) is not int or row_limit < 1:
        raise ReadOnlyQueryError("row_limit must be an int of at least 1")
    if role is not None and (not isinstance(role, str) or not role.strip()):
        raise ReadOnlyQueryError("role must be a non-empty string or None")
    timeout_ms = max(1, round(timeout_seconds * 1000))
    return sql, dict(parameters or {}), timeout_ms, row_limit, role
