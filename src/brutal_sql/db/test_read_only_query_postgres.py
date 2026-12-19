"""run_read_only on the local Docker Postgres (ANT-106 DoD 3 and 4).

Never skipped: start the database with `docker compose up -d`. The DELETE
and INSERT tests count the joins_shop rows before and after, so a write
that got through would show.
"""

import pytest
from sqlalchemy import create_engine, text

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_query import (
    QueryRows,
    QueryTimeoutError,
    ReadOnlyQueryError,
    ReadOnlyViolationError,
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


def test_delete_fails_because_the_transaction_is_read_only(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = count_rows(joins_shop_schema, "complaints")
    with pytest.raises(ReadOnlyViolationError, match="read-only transaction") as error:
        run_read_only(joins_shop_schema, f"DELETE FROM {S}.complaints")
    assert count_rows(joins_shop_schema, "complaints") == before
    assert_no_credentials(str(error.value), joins_shop_schema)
    assert joins_shop_schema.describe_database() in str(error.value)


def test_a_writing_cte_inside_a_select_is_refused_too(
    joins_shop_schema: ConnectionSettings,
) -> None:
    before = count_rows(joins_shop_schema, "complaints")
    sql = f"WITH gone AS (DELETE FROM {S}.complaints RETURNING id) SELECT * FROM gone"
    with pytest.raises(ReadOnlyViolationError):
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
    with pytest.raises(ReadOnlyQueryError, match="multiple commands") as error:
        run_read_only(joins_shop_schema, sql)
    assert not isinstance(error.value, ReadOnlyViolationError)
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
