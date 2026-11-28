"""Connection settings for benchmark scripts, read from POSTGRES_* variables."""

from collections.abc import Mapping

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.errors import ProcessingError

REQUIRED_KEYS = ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")


def settings_from_environment(environment: Mapping[str, str]) -> ConnectionSettings:
    """Build settings for the local Postgres from POSTGRES_* variables.

    Raises ProcessingError naming each missing key (never any value).
    """
    missing = [key for key in REQUIRED_KEYS if not environment.get(key)]
    if missing:
        raise ProcessingError(f"set {', '.join(missing)} in the environment")
    return ConnectionSettings(
        host=environment.get("POSTGRES_HOST", "127.0.0.1"),
        port=int(environment.get("POSTGRES_PORT", "5432")),
        database=environment["POSTGRES_DB"],
        schema_name="public",
        username=environment["POSTGRES_USER"],
        password=environment["POSTGRES_PASSWORD"],
    )
