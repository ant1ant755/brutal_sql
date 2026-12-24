"""A reader with a grant beyond reading is refused (ANT-125, review 2).

The reader may hold only CONNECT, USAGE on schemas and SELECT on tables.
Each test gives a throwaway role one more privilege on the local Docker
Postgres only, then checks that require_least_privilege, the setup and
run_answer all refuse it, and that the setup left the privilege as it was.
Throwaway roles, functions and large objects are dropped in finally. No
username or password is ever printed or compared in an assert.
Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterator

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.least_privilege import require_least_privilege
from brutal_sql.db.read_only_errors import ReadOnlyUserError
from brutal_sql.db.read_only_settings import (
    READ_ONLY_PASSWORD_KEY,
    READ_ONLY_USER_KEY,
)
from brutal_sql.db.read_only_user import connect
from brutal_sql.db.test_least_privilege_postgres import assert_no_credentials
from brutal_sql.db.test_privileged_reader_postgres import (  # noqa: F401 (fixture)
    ProbeMaker,
    admin_sql,
    make_role,
    refused_by_check_and_setup,
)
from brutal_sql.flow.run_answer import run_answer
from brutal_sql.sql import FilledQuery

pytestmark = pytest.mark.postgres

S = "joins_shop"
DEFINER = f"{S}.ant125_definer"


def refused_everywhere(
    probe: ConnectionSettings,
    admin: ConnectionSettings,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check, the setup and run_answer must all refuse probe."""
    refused_by_check_and_setup(probe, admin, expected)
    monkeypatch.setenv(READ_ONLY_USER_KEY, probe.username or "")
    monkeypatch.setenv(READ_ONLY_PASSWORD_KEY, probe.password or "")
    with pytest.raises(ReadOnlyUserError) as raised:
        run_answer(S, FilledQuery("SELECT 1"))
    assert expected in str(raised.value), "the privilege should be named"
    assert_no_credentials(str(raised.value), probe, admin)


def admin_value(admin: ConnectionSettings, sql: str, parameters: dict) -> object:
    """Return the one value sql gives when run as the admin."""
    with connect(admin) as connection:
        return connection.execute(sql, parameters).fetchone()[0]


@pytest.fixture
def large_object(joins_shop_schema: ConnectionSettings) -> Iterator[int]:
    """A throwaway large object made by the admin, unlinked afterwards."""
    oid = admin_value(joins_shop_schema, "SELECT lo_from_bytea(0, 'x')", {})
    try:
        yield int(oid)
    finally:
        with connect(joins_shop_schema) as connection:
            exists = connection.execute(
                "SELECT 1 FROM pg_largeobject_metadata WHERE oid = %(oid)s",
                {"oid": oid},
            ).fetchone()
            if exists:
                connection.execute("SELECT lo_unlink(%(oid)s)", {"oid": oid})


def test_execute_on_pg_read_file_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    grant = "GRANT EXECUTE ON FUNCTION pg_read_file(text) TO {}"
    admin_sql(joins_shop_schema, grant, probe.username or "")
    refused_everywhere(probe, joins_shop_schema, "EXECUTE on function", monkeypatch)
    kept = admin_value(
        joins_shop_schema,
        "SELECT has_function_privilege(%(role)s, 'pg_read_file(text)', 'EXECUTE')",
        {"role": probe.username},
    )
    if not kept:
        pytest.fail("setup must leave the grant as it was", pytrace=False)


def test_execute_on_lo_export_with_a_large_object_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    large_object: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    grant = "GRANT EXECUTE ON FUNCTION lo_export(oid, text) TO {}"
    admin_sql(joins_shop_schema, grant, probe.username or "")
    refused_everywhere(probe, joins_shop_schema, "EXECUTE on function", monkeypatch)


def test_an_owned_large_object_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    large_object: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    owner = f"ALTER LARGE OBJECT {large_object} OWNER TO {{}}"
    admin_sql(joins_shop_schema, owner, probe.username or "")
    refused_everywhere(probe, joins_shop_schema, "OWNS OBJECTS", monkeypatch)


def test_an_insert_grant_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    grant = "GRANT SELECT, INSERT ON {}.customer TO {}"
    admin_sql(joins_shop_schema, grant, S, probe.username or "")
    refused_everywhere(probe, joins_shop_schema, "INSERT on table", monkeypatch)


def test_select_with_grant_option_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    grant = "GRANT SELECT ON {}.customer TO {} WITH GRANT OPTION"
    admin_sql(joins_shop_schema, grant, S, probe.username or "")
    expected = "SELECT on table with grant option"
    refused_everywhere(probe, joins_shop_schema, expected, monkeypatch)


def test_a_default_privilege_entry_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    default = (
        "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} "
        "GRANT INSERT, UPDATE, DELETE, TRUNCATE ON TABLES TO {}"
    )
    admin = joins_shop_schema.username or ""
    admin_sql(joins_shop_schema, default, admin, S, probe.username or "")
    refused_everywhere(probe, joins_shop_schema, "on default privilege", monkeypatch)


@pytest.fixture
def privileged_definer(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
) -> Iterator[None]:
    """A SECURITY DEFINER function owned by a throwaway CREATEDB role,
    executable through PUBLIC; dropped afterwards."""
    owner = make_role("NOLOGIN CREATEDB", login=False)
    create = (
        f"CREATE FUNCTION {DEFINER}() RETURNS integer LANGUAGE sql "
        "SECURITY DEFINER AS 'SELECT 1'"
    )
    try:
        admin_sql(joins_shop_schema, create)
        admin_sql(joins_shop_schema, f"ALTER FUNCTION {DEFINER}() OWNER TO {{}}", owner)
        yield
    finally:
        admin_sql(joins_shop_schema, f"DROP FUNCTION IF EXISTS {DEFINER}()")


def test_a_privileged_security_definer_function_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    privileged_definer: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    expected = "CAN RUN A PRIVILEGED SECURITY DEFINER FUNCTION"
    refused_everywhere(probe, joins_shop_schema, expected, monkeypatch)


def test_a_plain_role_passes_on_the_default_container(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
) -> None:
    """The default container has no such function: a plain role passes."""
    probe = make_role()
    count = admin_value(
        joins_shop_schema, "SELECT count(*) FROM pg_proc WHERE prosecdef", {}
    )
    assert count == 0
    require_least_privilege(probe)
