"""A reader with a privileged attribute or membership is refused (ANT-125).

Each test makes throwaway roles on the local Docker Postgres only, with
random names and a random password that is never printed, and drops them
afterwards. Neither the check nor the setup may accept such a role, and
the setup must leave it exactly as it was. Usernames and passwords are never
compared in an assert. Never skipped: start the database with
`docker compose up -d`.
"""

import dataclasses
import secrets
from collections.abc import Callable, Iterator

import pytest
from psycopg import sql as psycopg_sql

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.least_privilege import require_least_privilege
from brutal_sql.db.read_only_errors import ReadOnlyUserError
from brutal_sql.db.read_only_settings import (
    READ_ONLY_PASSWORD_KEY,
    READ_ONLY_USER_KEY,
)
from brutal_sql.db.read_only_user import connect, ensure_read_only_user
from brutal_sql.db.test_least_privilege_postgres import assert_no_credentials
from brutal_sql.flow.run_answer import run_answer
from brutal_sql.sql import FilledQuery

pytestmark = pytest.mark.postgres

S = "joins_shop"
ProbeMaker = Callable[..., ConnectionSettings]


def admin_sql(admin: ConnectionSettings, statement: str, *names: str) -> None:
    """Run one statement as the admin; names fill its {} as identifiers."""
    identifiers = [psycopg_sql.Identifier(name) for name in names]
    with connect(admin) as connection:
        connection.execute(psycopg_sql.SQL(statement).format(*identifiers))


def create_login_role(
    admin: ConnectionSettings, name: str, attributes: str
) -> ConnectionSettings:
    """Create a login role with a random password; return its settings."""
    password = secrets.token_urlsafe(24)
    with connect(admin) as connection:
        verifier = connection.pgconn.encrypt_password(
            password.encode(), name.encode(), b"scram-sha-256"
        )
        statement = f"CREATE ROLE {{}} LOGIN {attributes} PASSWORD {{}}"
        connection.execute(
            psycopg_sql.SQL(statement).format(
                psycopg_sql.Identifier(name),
                psycopg_sql.Literal(verifier.decode()),
            )
        )
    return dataclasses.replace(admin, username=name, password=password)


@pytest.fixture
def make_role(joins_shop_schema: ConnectionSettings) -> Iterator[ProbeMaker]:
    """Make throwaway roles (login ones get a random password); drop all."""
    made: list[str] = []

    def make(attributes: str = "NOINHERIT", login: bool = True) -> object:
        name = f"ant125_probe_{secrets.token_hex(4)}"
        made.append(name)
        if login:
            return create_login_role(joins_shop_schema, name, attributes)
        admin_sql(joins_shop_schema, f"CREATE ROLE {{}} {attributes}", name)
        return name

    try:
        yield make
    finally:
        for name in reversed(made):
            admin_sql(joins_shop_schema, "DROP OWNED BY {}", name)
            admin_sql(joins_shop_schema, "DROP ROLE IF EXISTS {}", name)


def refused_by_check_and_setup(
    probe: ConnectionSettings, admin: ConnectionSettings, expected: str
) -> None:
    """Both the check and the setup must refuse probe, naming expected."""
    for attempt in (
        lambda: require_least_privilege(probe),
        lambda: ensure_read_only_user(admin, probe, [S]),
    ):
        with pytest.raises(ReadOnlyUserError) as raised:
            attempt()
        assert expected in str(raised.value), "the privilege should be named"
        assert_no_credentials(str(raised.value), probe, admin)


def require_membership_kept(admin: ConnectionSettings, member: str, role: str) -> None:
    """Fail, naming no role, unless member is still a member of role."""
    with connect(admin) as connection:
        row = connection.execute(
            "SELECT pg_has_role(%(member)s, %(role)s, 'MEMBER')",
            {"member": member, "role": role},
        ).fetchone()
    if not row[0]:
        pytest.fail("setup must leave the membership as it was", pytrace=False)


def test_a_member_of_the_admin_role_is_refused(
    make_role: ProbeMaker,
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review's escape: SET ROLE to the admin through a membership."""
    probe = make_role()
    admin_sql(
        joins_shop_schema,
        "GRANT {} TO {}",
        joins_shop_schema.username or "",
        probe.username or "",
    )
    refused_by_check_and_setup(probe, joins_shop_schema, "member of 1 other role")
    require_membership_kept(
        joins_shop_schema, probe.username or "", joins_shop_schema.username or ""
    )
    monkeypatch.setenv(READ_ONLY_USER_KEY, probe.username or "")
    monkeypatch.setenv(READ_ONLY_PASSWORD_KEY, probe.password or "")
    with pytest.raises(ReadOnlyUserError) as raised:
        run_answer(S, FilledQuery("SELECT 1"))
    assert_no_credentials(str(raised.value), probe, joins_shop_schema)


@pytest.mark.parametrize("built_in", ["pg_write_all_data", "pg_signal_backend"])
def test_a_member_of_a_built_in_role_is_refused(
    make_role: ProbeMaker, joins_shop_schema: ConnectionSettings, built_in: str
) -> None:
    probe = make_role()
    admin_sql(joins_shop_schema, "GRANT {} TO {}", built_in, probe.username or "")
    refused_by_check_and_setup(probe, joins_shop_schema, f"member of {built_in}")
    require_membership_kept(joins_shop_schema, probe.username or "", built_in)


def test_a_membership_through_a_middle_role_is_refused(
    make_role: ProbeMaker, joins_shop_schema: ConnectionSettings
) -> None:
    middle = make_role("NOLOGIN", login=False)
    probe = make_role()
    admin_sql(joins_shop_schema, "GRANT {} TO {}", "pg_write_all_data", middle)
    admin_sql(joins_shop_schema, "GRANT {} TO {}", middle, probe.username or "")
    refused_by_check_and_setup(probe, joins_shop_schema, "member of 1 other role")


def test_an_existing_superuser_is_left_as_it_was(
    make_role: ProbeMaker, joins_shop_schema: ConnectionSettings
) -> None:
    """Setup must not demote the role or reset its password."""
    probe = make_role("SUPERUSER")
    refused_by_check_and_setup(probe, joins_shop_schema, "SUPERUSER")
    other_password = dataclasses.replace(probe, password=secrets.token_urlsafe(24))
    with pytest.raises(ReadOnlyUserError):
        ensure_read_only_user(joins_shop_schema, other_password, [S])
    with connect(probe) as connection:
        row = connection.execute(
            "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
    assert row == (True,), "the superuser must keep its attribute and password"


def test_an_existing_role_that_only_reads_is_updated(
    make_role: ProbeMaker, joins_shop_schema: ConnectionSettings
) -> None:
    """A plain existing role passes, gets the reader's attributes, and the
    password from the settings."""
    probe = make_role("INHERIT")
    new_password = dataclasses.replace(probe, password=secrets.token_urlsafe(24))
    ensure_read_only_user(joins_shop_schema, new_password, [S])
    require_least_privilege(new_password)
    with connect(new_password) as connection:
        row = connection.execute(
            f"SELECT rolinherit, (SELECT count(*) FROM {S}.customer) "
            "FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
    assert row == (False, 3)


def test_an_existing_role_that_owns_a_table_is_refused(
    make_role: ProbeMaker, joins_shop_schema: ConnectionSettings
) -> None:
    """An owner can change its table whatever is granted."""
    probe = make_role()
    admin_sql(
        joins_shop_schema,
        "CREATE TABLE {}.ant125_owned (id integer)",
        S,
    )
    admin_sql(
        joins_shop_schema,
        "ALTER TABLE {}.ant125_owned OWNER TO {}",
        S,
        probe.username or "",
    )
    refused_by_check_and_setup(probe, joins_shop_schema, "OWNS OBJECTS")
