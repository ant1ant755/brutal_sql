"""Connection settings for the app from environment variables or a .env file.

Reads the same keys as .env.example: POSTGRES_HOST (default 127.0.0.1),
POSTGRES_PORT (default 5432), POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD.
A value set in the environment wins over the .env file. Errors name only the
missing key, never a value.

BRUTAL_SQL_READ_ONLY_ROLE is optional: a database role generated SQL runs as
(SET LOCAL ROLE, see read_only_query.py). It is an extra layer, not a
protection: a superuser POSTGRES_USER can switch back to itself. The real
fix is the least-privilege login user that answers run as (ANT-125, see
read_only_settings.py). Unset, SQL runs as the connecting user.
"""

import os
from pathlib import Path

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError

DEFAULT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = "5432"
REQUIRED_KEYS = ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")
READ_ONLY_ROLE_KEY = "BRUTAL_SQL_READ_ONLY_ROLE"


def read_env_file(path: Path) -> dict[str, str]:
    """Return KEY=VALUE pairs from a .env file, ignoring blanks and comments.

    A missing file gives an empty dict.
    """
    if not path.is_file():
        return {}
    pairs = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            pairs[key.strip()] = value.strip().strip("'\"")
    return pairs


def connection_settings_from_environment(
    schema_name: str, env_file: Path = DEFAULT_ENV_FILE
) -> ConnectionSettings:
    """Return settings for schema_name from the environment, else from env_file.

    Raises ProcessingError naming the first required key that is not set, or
    a port that is not a number.
    """
    file_values = read_env_file(env_file)

    def value_of(key: str, default: str | None = None) -> str | None:
        return os.environ.get(key) or file_values.get(key) or default

    missing = [key for key in REQUIRED_KEYS if not value_of(key)]
    if missing:
        raise ProcessingError(f"{missing[0]} is not set in the environment or .env")
    port = value_of("POSTGRES_PORT", DEFAULT_PORT)
    if not port or not port.isdigit():
        raise ProcessingError("POSTGRES_PORT must be a number")
    return ConnectionSettings(
        host=value_of("POSTGRES_HOST", DEFAULT_HOST) or DEFAULT_HOST,
        port=int(port),
        database=value_of("POSTGRES_DB") or "",
        schema_name=schema_name,
        username=value_of("POSTGRES_USER"),
        password=value_of("POSTGRES_PASSWORD"),
    )


def read_only_role_from_environment(env_file: Path = DEFAULT_ENV_FILE) -> str | None:
    """Return BRUTAL_SQL_READ_ONLY_ROLE from the environment, else env_file.

    Unset or blank gives None: generated SQL then runs as the connecting
    user.
    """
    value = os.environ.get(READ_ONLY_ROLE_KEY) or read_env_file(env_file).get(
        READ_ONLY_ROLE_KEY
    )
    if not value or not value.strip():
        return None
    return value.strip()
