"""Check that a connection's user can do no more than read (ANT-125).

Answers are only run as a user with none of SUPERUSER, CREATEROLE,
CREATEDB, REPLICATION or BYPASSRLS, and with no privileges of the
server-file roles (pg_read_server_files, pg_write_server_files,
pg_execute_server_program). require_least_privilege refuses any other user,
e.g. a .env that names the admin user as the read-only one. Messages name
the database only by host, port and name, and never the user.
"""

import psycopg

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_user import (
    SERVER_FILE_ROLES,
    ReadOnlyUserError,
    connect,
    driver_failure,
)
from brutal_sql.errors import SanitizedDriverError

ROLE_ATTRIBUTE_NAMES = (
    "SUPERUSER",
    "CREATEROLE",
    "CREATEDB",
    "REPLICATION",
    "BYPASSRLS",
)
ROLE_PRIVILEGES = (
    "SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls, "
    + ", ".join(
        f"pg_has_role(current_user, '{role}', 'MEMBER')" for role in SERVER_FILE_ROLES
    )
    + " FROM pg_roles WHERE rolname = current_user"
)


def require_least_privilege(settings: ConnectionSettings) -> None:
    """Raise ReadOnlyUserError unless the user of settings can only read.

    The error lists the extra privileges found (e.g. SUPERUSER), and is
    also raised, masked, when the database cannot be reached.
    """
    if not isinstance(settings, ConnectionSettings):
        raise ReadOnlyUserError("settings must be ConnectionSettings")
    try:
        with connect(settings) as connection:
            flags = connection.execute(ROLE_PRIVILEGES).fetchone()
    except psycopg.Error as error:
        failure = driver_failure("checking the read-only user", error, settings)
        raise failure from SanitizedDriverError(str(failure))
    extra = extra_privileges(flags)
    if extra:
        raise ReadOnlyUserError(
            f"the read-only connection to {settings.describe_database()} has more "
            f"than read access ({', '.join(extra)}); answers are not run with it"
        )


def extra_privileges(flags: tuple[bool, ...] | None) -> list[str]:
    """Return the names of the privileges set in flags (ROLE_PRIVILEGES order).

    None (no pg_roles row) gives ["UNKNOWN ROLE"].
    """
    if flags is None:
        return ["UNKNOWN ROLE"]
    names = ROLE_ATTRIBUTE_NAMES + SERVER_FILE_ROLES
    if len(flags) != len(names):
        raise ReadOnlyUserError(f"expected {len(names)} privilege flags")
    return [name for name, flag in zip(names, flags) if flag]
