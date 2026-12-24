"""Check that a connection's user can do no more than read (ANT-125).

Answers are only run as a user with none of SUPERUSER, CREATEROLE,
CREATEDB, REPLICATION or BYPASSRLS, that owns no object and is a member of
no role at all (see role_privileges.py). require_least_privilege refuses
any other user, e.g. a .env that names the admin user as the read-only one,
or a user granted the admin role. Messages name the database only by host,
port and name, and never a user.
"""

import psycopg

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_errors import ReadOnlyUserError
from brutal_sql.db.read_only_user import connect, driver_failure
from brutal_sql.db.role_privileges import find_extra_privileges
from brutal_sql.errors import SanitizedDriverError

__all__ = ["ReadOnlyUserError", "require_least_privilege"]


def require_least_privilege(settings: ConnectionSettings) -> None:
    """Raise ReadOnlyUserError unless the user of settings can only read.

    The error lists the extra privileges found (e.g. SUPERUSER, member of
    pg_write_all_data), and is also raised, masked, when the database
    cannot be reached.
    """
    if not isinstance(settings, ConnectionSettings) or not settings.username:
        raise ReadOnlyUserError("settings must be ConnectionSettings with a user")
    try:
        with connect(settings) as connection:
            extra = find_extra_privileges(connection, settings.username)
    except psycopg.Error as error:
        failure = driver_failure("checking the read-only user", error, settings)
        raise failure from SanitizedDriverError(str(failure))
    if extra:
        raise ReadOnlyUserError(
            f"the read-only connection to {settings.describe_database()} has more "
            f"than read access ({', '.join(extra)}); answers are not run with it"
        )
