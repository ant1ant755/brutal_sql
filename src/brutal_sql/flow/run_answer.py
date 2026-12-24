"""Run a chosen answer's SQL as the least-privilege database user (ANT-125).

Generated SQL never runs as the admin user that reads the schema. run_answer
takes the read-only connection from the environment
(BRUTAL_SQL_READ_ONLY_USER / BRUTAL_SQL_READ_ONLY_PASSWORD, see
db/read_only_settings.py), checks its user can do no more than read
(db/least_privilege.py), then runs the statement through the read-only
runner (db/read_only_query.py: statement guard, read-only transaction,
statement timeout, row cap). With no read-only connection set up, the answer
is not run: ReadOnlyConnectionNotConfiguredError says which keys to add.
"""

from pathlib import Path

from brutal_sql.db.environment import DEFAULT_ENV_FILE
from brutal_sql.db.least_privilege import require_least_privilege
from brutal_sql.db.read_only_query import (
    DEFAULT_ROW_LIMIT,
    DEFAULT_STATEMENT_TIMEOUT_SECONDS,
    QueryRows,
    run_read_only,
)
from brutal_sql.db.read_only_settings import require_read_only_settings
from brutal_sql.errors import ProcessingError
from brutal_sql.sql import FilledQuery


def run_answer(
    schema: str,
    query: FilledQuery,
    *,
    env_file: Path = DEFAULT_ENV_FILE,
    timeout_seconds: float = DEFAULT_STATEMENT_TIMEOUT_SECONDS,
    row_limit: int = DEFAULT_ROW_LIMIT,
) -> QueryRows:
    """Run query (e.g. ChosenVersion.query) on schema as the read-only user.

    Raises ProcessingError if query is not a FilledQuery;
    ReadOnlyConnectionNotConfiguredError if no read-only connection is set;
    ReadOnlyUserError if its user has more than read access or cannot
    connect; and every error of run_read_only.
    """
    if not isinstance(query, FilledQuery):
        raise ProcessingError(
            f"query must be a FilledQuery, got {type(query).__name__}"
        )
    settings = require_read_only_settings(schema, env_file)
    require_least_privilege(settings)
    return run_read_only(
        settings,
        query.sql,
        query.parameters,
        timeout_seconds=timeout_seconds,
        row_limit=row_limit,
    )
