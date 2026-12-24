"""What a database role can do beyond reading (ANT-125).

The least-privilege user that runs answers must have none of SUPERUSER,
CREATEROLE, CREATEDB, REPLICATION or BYPASSRLS, must own no table, schema,
function or database (an owner may change what it owns, whatever is
granted), and must be a member of no role at all. Membership is refused
outright, whatever the role and whether or not the user inherits it: a
member can SET ROLE to it (e.g. to the admin, or to pg_write_all_data or
pg_signal_backend), and a role granted through a middle role starts with
a direct membership too. The setup in read_only_user.py grants no role,
so its own user always passes.

Only built-in roles (pg_*) are named in a message; any other role is only
counted, because its name may be a database username.
"""

from collections.abc import Sequence

import psycopg

from brutal_sql.db.read_only_errors import ReadOnlyUserError

ROLE_ATTRIBUTE_NAMES = (
    "SUPERUSER",
    "CREATEROLE",
    "CREATEDB",
    "REPLICATION",
    "BYPASSRLS",
    "OWNS OBJECTS",
)
BUILT_IN_ROLE_PREFIX = "pg_"
ROLE_PRIVILEGES = """SELECT role.rolsuper, role.rolcreaterole, role.rolcreatedb,
    role.rolreplication, role.rolbypassrls,
    EXISTS (SELECT 1 FROM pg_class WHERE relowner = role.oid)
        OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner = role.oid)
        OR EXISTS (SELECT 1 FROM pg_proc WHERE proowner = role.oid)
        OR EXISTS (SELECT 1 FROM pg_database WHERE datdba = role.oid),
    ARRAY(SELECT granted.rolname FROM pg_auth_members AS membership
          JOIN pg_roles AS granted ON granted.oid = membership.roleid
          WHERE membership.member = role.oid ORDER BY 1)
FROM pg_roles AS role WHERE role.rolname = %(name)s"""


def find_extra_privileges(connection: psycopg.Connection, role_name: str) -> list[str]:
    """Return what role_name can do beyond reading (see extra_privileges).

    An empty list means it can only read; ["UNKNOWN ROLE"] means it does
    not exist.
    """
    row = connection.execute(ROLE_PRIVILEGES, {"name": role_name}).fetchone()
    return extra_privileges(row)


def extra_privileges(row: Sequence[object] | None) -> list[str]:
    """Return the attribute names set in row, then its role memberships.

    row is a ROLE_PRIVILEGES row: the six attribute flags, then the names
    of the roles it is a member of. Built-in roles are named ("member of
    pg_signal_backend"), other roles counted ("member of 1 other role").
    None (no such role) gives ["UNKNOWN ROLE"]. Raises ReadOnlyUserError
    for a row of another shape.
    """
    if row is None:
        return ["UNKNOWN ROLE"]
    if len(row) != len(ROLE_ATTRIBUTE_NAMES) + 1 or not isinstance(row[-1], list):
        raise ReadOnlyUserError("expected six attribute flags and a role list")
    extra = [name for name, flag in zip(ROLE_ATTRIBUTE_NAMES, row) if flag]
    roles = row[-1]
    extra += [
        f"member of {role}" for role in roles if role.startswith(BUILT_IN_ROLE_PREFIX)
    ]
    others = sum(1 for role in roles if not role.startswith(BUILT_IN_ROLE_PREFIX))
    if others:
        extra.append(f"member of {others} other role{'s' if others > 1 else ''}")
    return extra
