"""Run generated SQL from a page, only as the least-privilege reader (ANT-109).

Every SQL the app builds and runs (the Ask page's answer and its "Run best
match" preview, and the Join trees page's "Run query") goes through
brutal_sql.flow.run_answer: the read-only database user, a statement guard,
a read-only transaction, a statement timeout and a row cap. There is no
admin fallback: with no read-only user set up, the page shows run_answer's
setup error. Every failure is shown as one line starting with RUN_FAILED;
messages name a database only by host, port and name.
"""

import logging
from collections.abc import Sequence
from typing import Any

import streamlit as st

from brutal_sql.db.environment import DEFAULT_ENV_FILE
from brutal_sql.db.read_only_query import QueryRows
from brutal_sql.errors import ProcessingError
from brutal_sql.flow.run_answer import run_answer
from brutal_sql.sql import FilledQuery

logger = logging.getLogger(__name__)

READER_ENV_FILE = DEFAULT_ENV_FILE
"""The .env file the read-only user's keys are read from (tests point it away)."""
RUN_FAILED = "The query failed"
"""How every failed run starts on the page."""
ANSWER_ROW_LIMIT = 50
"""How many rows of a chosen answer are shown."""
PREVIEW_ROW_LIMIT = 20
"""How many rows a preview ("Run best match", "Run query") shows."""
PreviewRows = tuple[list[str], list[tuple]]
"""A preview's rows as show_rows takes them: column names and rows."""


def run_generated(schema: str, query: FilledQuery, row_limit: int) -> QueryRows | None:
    """Return the first row_limit rows of query on schema, run as the reader.

    On any ProcessingError (no reader set up, a refused statement, a
    timeout, the database down) the error is shown on the page and logged,
    and None is returned: the page goes on without rows.
    """
    try:
        return run_answer(schema, query, env_file=READER_ENV_FILE, row_limit=row_limit)
    except ProcessingError as error:
        logger.warning("Generated SQL on schema %r was not run: %s", schema, error)
        st.error(f"{RUN_FAILED}: {error}")
        return None


def preview_rows(schema: str, sql: str) -> PreviewRows | None:
    """Return the first PREVIEW_ROW_LIMIT rows of a template with no values.

    The rows come as (column names, rows), as show_rows takes them; None
    when the run failed (the error is shown).
    """
    result = run_generated(schema, FilledQuery(sql), PREVIEW_ROW_LIMIT)
    if result is None:
        return None
    return list(result.columns), list(result.rows)


def records_of(columns: Sequence[str], rows: Sequence[tuple]) -> list[dict[str, Any]]:
    """Return rows as dicts; a column name used twice gets its position added."""
    names = [
        f"{name} ({index + 1})" if list(columns).count(name) > 1 else name
        for index, name in enumerate(columns)
    ]
    return [dict(zip(names, row)) for row in rows]
