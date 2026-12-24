"""Grants to PUBLIC on restricted built-in functions (ANT-125, review 3).

initdb keeps functions such as pg_read_file and lo_export from PUBLIC. A
grant to PUBLIC reaches every role, so a reader that could run one through
it is refused by require_least_privilege, the setup and run_answer. Each
test makes the PUBLIC grant on the local Docker Postgres only, revokes it in
finally and checks the function's ACL is back as it was. No username or
password is ever printed or compared in an assert.
Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.least_privilege import require_least_privilege
from brutal_sql.db.test_privileged_reader_postgres import (  # noqa: F401 (fixture)
    ProbeMaker,
    admin_sql,
    make_role,
)
from brutal_sql.db.test_reader_grants_postgres import (  # noqa: F401 (fixture)
    admin_value,
    large_object,
    refused_everywhere,
)

pytestmark = pytest.mark.postgres

EXPECTED = "CAN RUN A RESTRICTED BUILT-IN FUNCTION"
FUNCTION_ACL = "SELECT proacl::text FROM pg_proc WHERE oid = %(function)s::regprocedure"


@contextmanager
def granted_to_public(admin: ConnectionSettings, function: str) -> Iterator[None]:
    """GRANT EXECUTE on function to PUBLIC; revoke it and check the ACL."""
    before = admin_value(admin, FUNCTION_ACL, {"function": function})
    try:
        admin_sql(admin, f"GRANT EXECUTE ON FUNCTION {function} TO PUBLIC")
        yield
    finally:
        admin_sql(admin, f"REVOKE EXECUTE ON FUNCTION {function} FROM PUBLIC")
    after = admin_value(admin, FUNCTION_ACL, {"function": function})
    assert after == before, "the built-in ACL should be back as it was"


def test_pg_read_file_granted_to_public_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    with granted_to_public(joins_shop_schema, "pg_read_file(text)"):
        refused_everywhere(probe, joins_shop_schema, EXPECTED, monkeypatch)
    require_least_privilege(probe)


def test_lo_export_granted_to_public_with_a_readable_large_object_is_refused(
    make_role: ProbeMaker,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    large_object: int,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = make_role()
    readable = f"GRANT SELECT ON LARGE OBJECT {large_object} TO PUBLIC"
    with granted_to_public(joins_shop_schema, "lo_export(oid, text)"):
        admin_sql(joins_shop_schema, readable)
        refused_everywhere(probe, joins_shop_schema, EXPECTED, monkeypatch)
    require_least_privilege(probe)
