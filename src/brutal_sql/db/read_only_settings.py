"""Settings of the least-privilege connection that runs answers (ANT-125).

Generated SQL runs as a separate database user that can only read the
target schema: BRUTAL_SQL_READ_ONLY_USER with BRUTAL_SQL_READ_ONLY_PASSWORD.
Host, port and database are the POSTGRES_* ones (see environment.py); the
admin POSTGRES_USER keeps reading the schema. A value set in the environment
wins over the .env file. Errors name only a key, never a value.

Unset, there is no read-only connection, and answers are not run
(require_read_only_settings): falling back to the admin user is the gap
this connection closes. Create the user on the local container with
`python -m brutal_sql.db.read_only_user <schema>...`.
"""

import dataclasses
import os
from pathlib import Path

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.environment import (
    DEFAULT_ENV_FILE,
    connection_settings_from_environment,
    read_env_file,
)
from brutal_sql.errors import ProcessingError

READ_ONLY_USER_KEY = "BRUTAL_SQL_READ_ONLY_USER"
READ_ONLY_PASSWORD_KEY = "BRUTAL_SQL_READ_ONLY_PASSWORD"
SETUP_COMMAND = "python -m brutal_sql.db.read_only_user <schema>"


class ReadOnlyConnectionNotConfiguredError(ProcessingError):
    """No read-only connection is set up, so answers are not run."""


def read_only_settings_from_environment(
    schema_name: str, env_file: Path = DEFAULT_ENV_FILE
) -> ConnectionSettings | None:
    """Return the read-only user's settings for schema_name, or None if unset.

    Raises ProcessingError naming the key when only one of the two keys is
    set, and for every error of connection_settings_from_environment.
    """
    file_values = read_env_file(env_file)
    username = _value_of(READ_ONLY_USER_KEY, file_values)
    password = _value_of(READ_ONLY_PASSWORD_KEY, file_values)
    if username is None and password is None:
        return None
    if username is None or password is None:
        missing = READ_ONLY_USER_KEY if username is None else READ_ONLY_PASSWORD_KEY
        raise ProcessingError(
            f"{missing} is not set in the environment or .env; set both "
            f"{READ_ONLY_USER_KEY} and {READ_ONLY_PASSWORD_KEY}, or neither"
        )
    admin = connection_settings_from_environment(schema_name, env_file)
    return dataclasses.replace(admin, username=username, password=password)


def require_read_only_settings(
    schema_name: str, env_file: Path = DEFAULT_ENV_FILE
) -> ConnectionSettings:
    """Return the read-only user's settings; raise if they are not set.

    Raises ReadOnlyConnectionNotConfiguredError when neither key is set,
    and every error of read_only_settings_from_environment.
    """
    settings = read_only_settings_from_environment(schema_name, env_file)
    if settings is None:
        raise ReadOnlyConnectionNotConfiguredError(
            "answers run only as the least-privilege database user, and none is "
            f"set: add {READ_ONLY_USER_KEY} and {READ_ONLY_PASSWORD_KEY} to .env "
            f"(see .env.example), then create the user with `{SETUP_COMMAND}`"
        )
    return settings


def _value_of(key: str, file_values: dict[str, str]) -> str | None:
    """Return the non-blank value of key from the environment, else the file."""
    value = os.environ.get(key) or file_values.get(key)
    if not value or not value.strip():
        return None
    return value
