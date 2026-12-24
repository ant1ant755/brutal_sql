"""Create the least-privilege user that runs answers, idempotently (ANT-125).

ensure_read_only_user connects as the admin user and makes sure the
read-only user exists with LOGIN and nothing else: no SUPERUSER, CREATEDB,
CREATEROLE, REPLICATION or BYPASSRLS, and no role membership (see
role_privileges.py). It holds CONNECT on the database and, on each given
schema, USAGE and SELECT on every table (any other table privilege is
revoked first). An existing role is only updated (attributes, password)
when it already can do no more than read, e.g. on a re-run; any other
existing role is refused and left exactly as it was, so a typo in .env
never demotes or locks out another role. Grants from an earlier run on
schemas not named now are kept: revoke them by hand.

Like every role, the user keeps what PUBLIC holds: TEMP on the database,
USAGE on the public schema and EXECUTE on functions such as
pg_advisory_lock. The answer runner stops the first in its read-only
transaction, and advisory locks end with its connection. If an admin
installs dblink, a statement that knew the reader's password could open a
second connection that is not read only, still limited to the reader's
grants; generated SQL never knows the password.

Requires Postgres 15 or later, like require_least_privilege.

The password is never sent in plain text: the client hashes it into a
SCRAM verifier first, so not even a failed statement in the server log
holds it. It only sets up a local database (127.0.0.1, localhost or ::1);
create the user by hand anywhere else. Errors are masked with both users'
settings and name the database only by host, port and name.

Run it as `python -m brutal_sql.db.read_only_user <schema> [<schema>...]`
after adding BRUTAL_SQL_READ_ONLY_USER and BRUTAL_SQL_READ_ONLY_PASSWORD to
.env.
"""

import logging
import sys
from collections.abc import Sequence

import psycopg
from psycopg import sql as psycopg_sql

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.credential_masking import MASK, mask_credentials
from brutal_sql.db.environment import connection_settings_from_environment
from brutal_sql.db.read_only_errors import ReadOnlyUserError
from brutal_sql.db.read_only_settings import (
    READ_ONLY_USER_KEY,
    require_read_only_settings,
)
from brutal_sql.db.role_privileges import find_extra_privileges
from brutal_sql.errors import ProcessingError, SanitizedDriverError

logger = logging.getLogger(__name__)

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ROLE_ATTRIBUTES = (
    "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT"
)
ROLE_EXISTS = "SELECT 1 FROM pg_roles WHERE rolname = %(name)s"


def ensure_read_only_user(
    admin: ConnectionSettings, reader: ConnectionSettings, schemas: Sequence[str]
) -> None:
    """Create or update the read-only user of reader; grant it read on schemas.

    Raises ReadOnlyUserError for bad input (see _check_setup_input), and,
    masked, when the database refuses a step (e.g. a schema that does not
    exist). The role is checked before any change (an existing role) and
    again after the grants, with the same rule as require_least_privilege,
    so setup never succeeds for a user whose answers would be refused.
    Nothing is committed unless every step succeeds.
    """
    _check_setup_input(admin, reader, schemas)
    try:
        with connect(admin) as connection:
            _create_or_update_role(connection, reader)
            _grant_read_access(connection, reader, schemas)
            _refuse_a_privileged_role(connection, reader)
    except psycopg.Error as error:
        failure = driver_failure("setting up the read-only user", error, admin, reader)
        raise failure from SanitizedDriverError(str(failure))


def connect(settings: ConnectionSettings) -> psycopg.Connection:
    """Open a psycopg connection for settings. Never log its repr or info."""
    return psycopg.connect(
        host=settings.host,
        port=settings.port,
        dbname=settings.database,
        user=settings.username,
        password=settings.password,
        connect_timeout=settings.connect_timeout_seconds,
    )


def driver_failure(
    action: str, error: psycopg.Error, *settings: ConnectionSettings
) -> ReadOnlyUserError:
    """Return the masked error to raise for a failed database step."""
    detail = f"{type(error).__name__} (SQLSTATE {error.sqlstate})"
    primary = error.diag.message_primary or str(error)
    if primary:
        detail += f": {mask_every_credential(primary, *settings)}"
    where = settings[0].describe_database()
    return ReadOnlyUserError(f"{action} on {where} failed: {detail}")


def mask_every_credential(text: str, *settings: ConnectionSettings) -> str:
    """Return text with the usernames and passwords of all settings masked.

    The longest secret goes first, so a user name that starts with another
    (e.g. "shop" and "shop_reader") leaves no part of itself behind.
    """
    secrets = {
        secret
        for each in settings
        for secret in (each.username, each.password)
        if secret
    }
    blank = ConnectionSettings("localhost", 1, "none", "none")
    masked = mask_credentials(text, blank)
    for secret in sorted(secrets, key=len, reverse=True):
        masked = masked.replace(secret, MASK)
    return masked


def _create_or_update_role(
    connection: psycopg.Connection, reader: ConnectionSettings
) -> None:
    """Create the role, or reset the attributes of one that can only read
    already; set its password. Raises ReadOnlyUserError, changing nothing,
    for an existing role with more than read access."""
    role = psycopg_sql.Identifier(reader.username)
    exists = connection.execute(ROLE_EXISTS, {"name": reader.username}).fetchone()
    if exists:
        _refuse_a_privileged_role(connection, reader)
    verb = "ALTER" if exists else "CREATE"
    statement = f"{verb} ROLE {{}} WITH {ROLE_ATTRIBUTES} PASSWORD {{}}"
    verifier = _password_verifier(connection, reader)
    connection.execute(
        psycopg_sql.SQL(statement).format(role, psycopg_sql.Literal(verifier))
    )


def _refuse_a_privileged_role(
    connection: psycopg.Connection, reader: ConnectionSettings
) -> None:
    """Raise ReadOnlyUserError if the reader role can do more than read; the
    message names the privileges, never the role."""
    extra = find_extra_privileges(connection, reader.username)
    if extra:
        raise ReadOnlyUserError(
            f"the role named by {READ_ONLY_USER_KEY} has more than read "
            f"access ({', '.join(extra)}); setup changed nothing: name a new "
            "user, or remove those privileges by hand"
        )


def _password_verifier(
    connection: psycopg.Connection, reader: ConnectionSettings
) -> str:
    """Return the SCRAM verifier of the reader's password, made on the client."""
    verifier = connection.pgconn.encrypt_password(
        reader.password.encode(), reader.username.encode(), b"scram-sha-256"
    )
    return verifier.decode()


def _grant_read_access(
    connection: psycopg.Connection,
    reader: ConnectionSettings,
    schemas: Sequence[str],
) -> None:
    """Grant CONNECT on the database, and USAGE plus SELECT only on schemas."""
    role = psycopg_sql.Identifier(reader.username)
    database = psycopg_sql.Identifier(reader.database)
    connection.execute(
        psycopg_sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, role)
    )
    for schema in schemas:
        name = psycopg_sql.Identifier(schema)
        for statement in (
            "REVOKE CREATE ON SCHEMA {} FROM {}",
            "GRANT USAGE ON SCHEMA {} TO {}",
            "REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {}",
            "GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}",
        ):
            connection.execute(psycopg_sql.SQL(statement).format(name, role))


def _check_setup_input(admin: object, reader: object, schemas: object) -> None:
    """Raise ReadOnlyUserError unless both are ConnectionSettings with
    credentials, on the same local database, with different user names, and
    schemas is a non-empty sequence of non-blank names."""
    if not isinstance(admin, ConnectionSettings) or not isinstance(
        reader, ConnectionSettings
    ):
        raise ReadOnlyUserError("admin and reader must be ConnectionSettings")
    if not admin.username or not reader.username or not reader.password:
        raise ReadOnlyUserError("admin and reader settings must hold credentials")
    if admin.username == reader.username:
        raise ReadOnlyUserError("the read-only user must not be the admin user")
    if reader.describe_database() != admin.describe_database():
        raise ReadOnlyUserError("admin and reader must name the same database")
    if admin.host not in LOCAL_HOSTS:
        raise ReadOnlyUserError(
            "the read-only user is only set up on a local database; "
            "create it by hand on any other"
        )
    if isinstance(schemas, str) or not isinstance(schemas, Sequence) or not schemas:
        raise ReadOnlyUserError("schemas must be a non-empty sequence of names")
    if not all(isinstance(name, str) and name.strip() for name in schemas):
        raise ReadOnlyUserError("every schema must be a non-blank name")


def main(arguments: Sequence[str]) -> int:
    """Set up the read-only user from .env for the schemas named in arguments.

    Prints the database (host, port and name) and the schemas, never a
    credential. Returns 0 on success, 1 on an error, 2 for no schema.
    """
    if not arguments:
        print("usage: python -m brutal_sql.db.read_only_user <schema>...")
        return 2
    try:
        admin = connection_settings_from_environment(arguments[0])
        reader = require_read_only_settings(arguments[0])
        ensure_read_only_user(admin, reader, list(arguments))
    except ProcessingError as error:
        logger.error("read-only user setup failed: %s", error)
        print(f"error: {error}", file=sys.stderr)
        return 1
    where = admin.describe_database()
    print(f"read-only user ready on {where} for: {', '.join(arguments)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
