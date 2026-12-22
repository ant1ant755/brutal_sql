"""run_read_only on the local Docker Postgres (ANT-106 DoD 3 and 4).

Never skipped: start the database with `docker compose up -d`. The DELETE
and INSERT tests count the joins_shop rows before and after, so a write
that got through would show.
"""

import logging
from collections.abc import Iterator

import psycopg
import pytest
from sqlalchemy import create_engine, text

from brutal_sql.db import read_only_query
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_query import (
    QueryRows,
    QueryTimeoutError,
    ReadOnlyQueryError,
    ReadOnlyViolationError,
    RefusedStatementError,
    run_read_only,
)

pytestmark = pytest.mark.postgres

S = "joins_shop"
SECRET_MESSAGE = "an error message names a database credential"


def count_rows(settings: ConnectionSettings, table: str) -> int:
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.connect() as connection:
            return connection.execute(text(f"SELECT COUNT(*) FROM {S}.{table}")).one()[
                0
            ]
    finally:
        engine.dispose()


def assert_no_credentials(message: str, settings: ConnectionSettings) -> None:
    """Fail, printing neither, if the message holds the user or password.

    The database name may equal the user name locally, so the allowed
    host:port/database part is taken out first.
    """
    rest = message.replace(settings.describe_database(), "")
    if any(
        secret and secret in rest for secret in (settings.username, settings.password)
    ):
        pytest.fail(SECRET_MESSAGE, pytrace=False)


def test_select_with_a_bound_value_returns_its_rows(
    joins_shop_schema: ConnectionSettings,
) -> None:
    result = run_read_only(
        joins_shop_schema,
        f'SELECT "id", "name" FROM {S}.customer WHERE "id" = %(value1)s',
        {"value1": 1},
    )
    assert result == QueryRows(("id", "name"), ((1, "Alice"),))


def test_rows_are_cut_at_the_row_limit(joins_shop_schema: ConnectionSettings) -> None:
    sql = f"SELECT id FROM {S}.customer ORDER BY id"
    result = run_read_only(joins_shop_schema, sql, row_limit=2)
    assert len(result.rows) == 2
    assert result.columns == ("id",)


DELETING_FUNCTION = f"""CREATE OR REPLACE FUNCTION {S}.ant106_delete_complaints()
    RETURNS void LANGUAGE sql AS $$ DELETE FROM {S}.complaints $$"""


@pytest.fixture
def deleting_function(joins_shop_schema: ConnectionSettings) -> Iterator[str]:
    """A function whose body is a hand-made DELETE; dropped afterwards."""
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            connection.execute(text(DELETING_FUNCTION))
        yield f"SELECT {S}.ant106_delete_complaints()"
        with engine.begin() as connection:
            connection.execute(text(f"DROP FUNCTION {S}.ant106_delete_complaints()"))
    finally:
        engine.dispose()


def test_delete_fails_because_the_transaction_is_read_only(
    joins_shop_schema: ConnectionSettings, deleting_function: str
) -> None:
    """The SELECT passes the statement check; the DELETE inside it reaches
    the server and fails there, because the transaction is read only."""
    before = count_rows(joins_shop_schema, "complaints")
    with pytest.raises(ReadOnlyViolationError, match="read-only transaction") as error:
        run_read_only(joins_shop_schema, deleting_function)
    assert not isinstance(error.value, RefusedStatementError), "it was sent"
    assert count_rows(joins_shop_schema, "complaints") == before
    assert_no_credentials(str(error.value), joins_shop_schema)
    assert joins_shop_schema.describe_database() in str(error.value)


def test_a_plain_delete_is_refused_before_it_is_sent(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = count_rows(joins_shop_schema, "complaints")
    with pytest.raises(RefusedStatementError, match="not DELETE"):
        run_read_only(joins_shop_schema, f"DELETE FROM {S}.complaints")
    assert count_rows(joins_shop_schema, "complaints") == before


def test_a_writing_cte_inside_a_select_is_refused_too(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = count_rows(joins_shop_schema, "complaints")
    sql = f"WITH gone AS (DELETE FROM {S}.complaints RETURNING id) SELECT * FROM gone"
    with pytest.raises(RefusedStatementError, match="DELETE"):
        run_read_only(joins_shop_schema, sql)
    assert count_rows(joins_shop_schema, "complaints") == before


def test_slow_query_stops_at_the_timeout_with_a_clear_error(
    joins_shop_schema: ConnectionSettings,
) -> None:
    with pytest.raises(QueryTimeoutError) as error:
        run_read_only(joins_shop_schema, "SELECT pg_sleep(5)", timeout_seconds=0.2)
    message = str(error.value)
    assert "stopped after the 0.2 s statement timeout" in message
    assert joins_shop_schema.describe_database() in message
    assert_no_credentials(message, joins_shop_schema)


def test_a_query_within_the_timeout_runs(joins_shop_schema: ConnectionSettings) -> None:
    result = run_read_only(
        joins_shop_schema, "SELECT 1 AS slept FROM pg_sleep(0.05)", timeout_seconds=5
    )
    assert result.rows == ((1,),)


def test_several_statements_in_one_string_are_refused(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = count_rows(joins_shop_schema, "customer")
    sql = (
        f"SELECT 1; COMMIT; INSERT INTO {S}.customer VALUES (96, 'Eve', 'NL'); "
        "SELECT 1"
    )
    with pytest.raises(RefusedStatementError, match="exactly one statement"):
        run_read_only(joins_shop_schema, sql)
    assert count_rows(joins_shop_schema, "customer") == before


def test_a_failed_query_with_values_never_repeats_them(
    joins_shop_schema: ConnectionSettings,
) -> None:
    sql = f'SELECT id FROM {S}.customer WHERE "id" = %(value1)s::int'
    with pytest.raises(ReadOnlyQueryError) as error:
        run_read_only(joins_shop_schema, sql, {"value1": "secret-value-xyz"})
    message = str(error.value)
    assert "secret-value-xyz" not in message, "a bound value was repeated"
    assert "SQLSTATE 22P02" in message
    assert_no_credentials(message, joins_shop_schema)


def test_an_unreachable_database_names_only_host_port_and_name(
    postgres_settings: ConnectionSettings,
) -> None:
    wrong = ConnectionSettings(
        "127.0.0.1",
        postgres_settings.port,
        "no_such_database_ant106",
        S,
        username=postgres_settings.username,
        password=postgres_settings.password,
    )
    with pytest.raises(ReadOnlyQueryError) as error:
        run_read_only(wrong, "SELECT 1")
    assert wrong.describe_database() in str(error.value)
    assert_no_credentials(str(error.value), wrong)
    assert_no_credentials(repr(error.value.__cause__), wrong)


def test_copy_to_program_and_to_a_file_are_refused_before_they_are_sent(
    joins_shop_schema: ConnectionSettings,
) -> None:
    for sql in (
        "COPY (SELECT 1) TO PROGRAM 'touch /tmp/ant106_never_written'",
        "COPY (SELECT 1) TO '/tmp/ant106_never_written.csv'",
    ):
        with pytest.raises(RefusedStatementError, match="not COPY"):
            run_read_only(joins_shop_schema, sql)
    rows = run_read_only(
        joins_shop_schema,
        "SELECT count(*) FROM pg_ls_dir('/tmp') AS name "
        "WHERE starts_with(name, 'ant106_never_written')",
    )
    assert rows.rows == ((0,),), "a refused COPY wrote a file"


def test_select_into_is_refused(joins_shop_schema: ConnectionSettings) -> None:
    with pytest.raises(RefusedStatementError, match="INTO"):
        run_read_only(joins_shop_schema, f"SELECT 1 AS one INTO {S}.ant106_copy")


def test_a_failed_rollback_keeps_the_statements_own_error(
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Only the runner's own rollback after the failed statement fails."""
    real_rollback, real_run = psycopg.Connection.rollback, read_only_query._run
    failing = []

    def run_then_fail_rollbacks(*args: object) -> object:
        failing.append(True)
        return real_run(*args)

    def rollback(self: psycopg.Connection) -> None:
        if failing:
            raise psycopg.OperationalError("rollback failed on purpose")
        real_rollback(self)

    monkeypatch.setattr(read_only_query, "_run", run_then_fail_rollbacks)
    monkeypatch.setattr(psycopg.Connection, "rollback", rollback)
    with caplog.at_level(logging.WARNING, "brutal_sql.db.read_only_query"):
        with pytest.raises(ReadOnlyQueryError, match="SQLSTATE 22012") as error:
            run_read_only(joins_shop_schema, "SELECT 1 / 0")
    assert "division by zero" in str(error.value)
    assert "rollback failed (OperationalError)" in caplog.text


def test_at_most_row_limit_plus_one_rows_are_fetched(
    joins_shop_schema: ConnectionSettings,
) -> None:
    """Row 4 would divide by zero: it must never be computed. (g - g), not
    0, so the planner does not fold the division in advance."""
    sql = (
        "SELECT CASE WHEN g > 3 THEN 1 / (g - g) ELSE g END AS g "
        "FROM generate_series(1, 10) AS g"
    )
    result = run_read_only(joins_shop_schema, sql, row_limit=2)
    assert result.rows == ((1,), (2,))
    assert result.truncated is True


def test_rows_within_the_limit_are_not_truncated(
    joins_shop_schema: ConnectionSettings,
) -> None:
    result = run_read_only(joins_shop_schema, "VALUES (1), (2)", row_limit=2)
    assert result.rows == ((1,), (2,))
    assert result.truncated is False


def test_a_read_only_role_runs_the_statement_as_that_role(
    joins_shop_schema: ConnectionSettings,
) -> None:
    """pg_read_all_data is built into Postgres 14+: no role is created."""
    sql = f"SELECT current_user, count(*) FROM {S}.customer"
    result = run_read_only(joins_shop_schema, sql, role="pg_read_all_data")
    assert result.rows == (("pg_read_all_data", 3),)


def test_a_read_only_role_blocks_a_direct_superuser_function_call(
    joins_shop_schema: ConnectionSettings,
) -> None:
    """Only the direct call: the role is an extra layer, not a boundary. A
    superuser login can switch back (set_config('role', ...)); see ANT-125."""
    with pytest.raises(ReadOnlyQueryError, match="SQLSTATE 42501"):
        run_read_only(
            joins_shop_schema,
            "SELECT pg_read_file('/etc/hostname')",
            role="pg_read_all_data",
        )


@pytest.mark.parametrize("role", ["ant106_no_such_role", 'x"; RESET ROLE; --'])
def test_an_unknown_or_odd_role_fails_without_running_anything(
    joins_shop_schema: ConnectionSettings, role: str
) -> None:
    with pytest.raises(ReadOnlyQueryError, match="SQLSTATE 22023"):
        run_read_only(joins_shop_schema, "SELECT 1", role=role)


def test_several_statements_still_fail_at_the_server_past_the_guard(
    joins_shop_schema: ConnectionSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second layer: with the guard switched off, the server-side cursor
    still refuses a string of several statements, and nothing is written."""
    monkeypatch.setattr(
        read_only_query, "require_read_only_statement", lambda sql: None
    )
    before = count_rows(joins_shop_schema, "complaints")
    sql = f"SELECT 1; DELETE FROM {S}.complaints; SELECT 2"
    with pytest.raises(ReadOnlyQueryError, match="SQLSTATE 42601"):
        run_read_only(joins_shop_schema, sql)
    assert count_rows(joins_shop_schema, "complaints") == before
