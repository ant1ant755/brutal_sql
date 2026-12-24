"""Generated SQL as the least-privilege user on the local container (ANT-125).

The reader fixture sets the user up (idempotently) on the local Docker
Postgres only, from BRUTAL_SQL_READ_ONLY_USER / _PASSWORD in .env. Every
escalation must fail with SQLSTATE 42501 (insufficient privilege), so it is
the user's privileges that stop it, not the guard or the read-only
transaction. Usernames and passwords are never compared in an assert:
pytest would print both sides.
Never skipped: start the database with `docker compose up -d`.
"""

import psycopg
import pytest

from brutal_sql.db import read_only_query
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.least_privilege import require_least_privilege
from brutal_sql.db.read_only_query import ReadOnlyQueryError, run_read_only
from brutal_sql.db.read_only_settings import read_only_settings_from_environment
from brutal_sql.db.read_only_user import (
    ReadOnlyUserError,
    connect,
    ensure_read_only_user,
)

pytestmark = pytest.mark.postgres

S = "joins_shop"
SECRET_MESSAGE = "a message or a row names a database credential"
NOT_PERMITTED = "SQLSTATE 42501"
ESCALATE = "SELECT set_config('role', %(target)s, true)"
ESCALATE_IN_XML = (
    "SELECT query_to_xml('SELECT set_config(''role'', ' || "
    "quote_literal(%(target)s) || ', true)', false, false, '')"
)


@pytest.fixture
def reader_settings(joins_shop_schema: ConnectionSettings) -> ConnectionSettings:
    """The least-privilege user, set up with SELECT on joins_shop only."""
    reader = read_only_settings_from_environment(S)
    if reader is None:
        pytest.fail(
            "set BRUTAL_SQL_READ_ONLY_USER and BRUTAL_SQL_READ_ONLY_PASSWORD in .env",
            pytrace=False,
        )
    ensure_read_only_user(joins_shop_schema, reader, [S])
    return reader


def assert_no_credentials(text: str, *settings: ConnectionSettings) -> None:
    """Fail, printing nothing secret, if text holds a user or password."""
    for each in settings:
        rest = text.replace(each.describe_database(), "")
        if any(secret and secret in rest for secret in (each.username, each.password)):
            pytest.fail(SECRET_MESSAGE, pytrace=False)


def refused(
    reader: ConnectionSettings, sql: str, parameters: dict | None = None
) -> str:
    """Run sql as the reader; it must fail for lack of privilege."""
    with pytest.raises(ReadOnlyQueryError) as raised:
        run_read_only(reader, sql, parameters)
    message = str(raised.value)
    assert NOT_PERMITTED in message, "a missing privilege should stop it"
    assert_no_credentials(message, reader)
    return message


def test_the_reader_reads_its_schema_as_itself(
    reader_settings: ConnectionSettings, joins_shop_schema: ConnectionSettings
) -> None:
    sql = (
        f"SELECT current_user = %(reader)s, session_user = %(reader)s, "
        f"current_user = %(admin)s, (SELECT count(*) FROM {S}.customer)"
    )
    names = {"reader": reader_settings.username, "admin": joins_shop_schema.username}
    result = run_read_only(reader_settings, sql, names)
    assert result.rows == ((True, True, False, 3),)


def test_the_reader_has_no_extra_privilege(reader_settings: ConnectionSettings) -> None:
    require_least_privilege(reader_settings)


def test_the_admin_is_refused_as_a_read_only_user(
    joins_shop_schema: ConnectionSettings,
) -> None:
    with pytest.raises(ReadOnlyUserError, match="SUPERUSER") as raised:
        require_least_privilege(joins_shop_schema)
    assert_no_credentials(str(raised.value), joins_shop_schema)


def test_setting_the_user_up_again_changes_nothing(
    reader_settings: ConnectionSettings, joins_shop_schema: ConnectionSettings
) -> None:
    ensure_read_only_user(joins_shop_schema, reader_settings, [S])
    require_least_privilege(reader_settings)
    rows = run_read_only(reader_settings, f"SELECT count(*) FROM {S}.customer").rows
    assert rows == ((3,),)


def test_another_schema_is_not_readable(
    reader_settings: ConnectionSettings, shop_schema: ConnectionSettings
) -> None:
    refused(reader_settings, "SELECT count(*) FROM ant8_shop.customer")


def test_a_missing_schema_fails_the_setup_masked(
    reader_settings: ConnectionSettings, joins_shop_schema: ConnectionSettings
) -> None:
    with pytest.raises(ReadOnlyUserError, match="SQLSTATE 3F000") as raised:
        ensure_read_only_user(joins_shop_schema, reader_settings, ["ant125_missing"])
    assert_no_credentials(str(raised.value), reader_settings, joins_shop_schema)


def test_pg_read_file_fails(reader_settings: ConnectionSettings) -> None:
    refused(reader_settings, "SELECT pg_read_file('/etc/hostname')")


def test_lo_export_fails(reader_settings: ConnectionSettings) -> None:
    refused(reader_settings, "SELECT lo_export(0, '/dev/null')")


def test_pg_terminate_backend_of_the_admin_fails(
    reader_settings: ConnectionSettings, joins_shop_schema: ConnectionSettings
) -> None:
    with connect(joins_shop_schema) as admin:
        pid = admin.execute("SELECT pg_backend_pid()").fetchone()[0]
        refused(reader_settings, "SELECT pg_terminate_backend(%(pid)s)", {"pid": pid})
        assert admin.execute("SELECT 1").fetchone() == (1,)


@pytest.mark.parametrize("sql", [ESCALATE, ESCALATE_IN_XML])
def test_set_config_role_to_the_admin_fails(
    reader_settings: ConnectionSettings,
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
    sql: str,
) -> None:
    """The ANT-106 escape, with the guard off: the admin name is bound."""
    monkeypatch.setattr(read_only_query, "require_read_only_statement", lambda s: None)
    refused(reader_settings, sql, {"target": joins_shop_schema.username})


@pytest.mark.parametrize("role", ["pg_execute_server_program", "pg_read_all_data"])
def test_set_config_role_to_a_built_in_role_fails(
    reader_settings: ConnectionSettings, role: str
) -> None:
    refused(reader_settings, ESCALATE, {"target": role})


def test_switching_back_to_the_session_user_gains_nothing(
    reader_settings: ConnectionSettings,
) -> None:
    sql = (
        "SELECT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) "
        "FROM (SELECT set_config('role', session_user, true)) AS switched"
    )
    assert run_read_only(reader_settings, sql).rows == ((False,),)


def test_copy_to_program_fails_through_the_runner_without_the_guard(
    reader_settings: ConnectionSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(read_only_query, "require_read_only_statement", lambda s: None)
    with pytest.raises(ReadOnlyQueryError) as raised:
        run_read_only(reader_settings, "COPY (SELECT 1) TO PROGRAM 'true'")
    assert "SQLSTATE 42601" in str(raised.value), "the cursor cannot DECLARE a COPY"
    assert_no_credentials(str(raised.value), reader_settings)


def test_copy_to_program_is_not_permitted_to_the_reader_at_all(
    reader_settings: ConnectionSettings,
) -> None:
    """The runner's cursor cannot run COPY for anyone, so this also runs it
    on a plain connection: the reader lacks the privilege itself."""
    with connect(reader_settings) as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("COPY (SELECT 1) TO PROGRAM 'true'")


def test_the_reader_cannot_write_even_outside_a_read_only_transaction(
    reader_settings: ConnectionSettings,
) -> None:
    with connect(reader_settings) as connection:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(f"DELETE FROM {S}.complaints")
