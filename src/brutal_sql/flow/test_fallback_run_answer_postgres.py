"""ANT-107 review: a fallback's SQL runs through run_answer as the reader.

The flow never runs a FallbackAnswer; the page runs its query with
run_answer (ANT-125), as the least-privilege user. A read returns rows; a
write is refused before it is sent. Uses the local Docker Postgres only;
never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.db.read_only_errors import RefusedStatementError
from brutal_sql.db.test_least_privilege_postgres import (  # noqa: F401 (fixture)
    assert_no_credentials,
    reader_settings,
)
from brutal_sql.flow.answer_question import (
    ANSWERED_BY_FALLBACK,
    Answer,
    answer_with_operators,
)
from brutal_sql.flow.fallback import FallbackAnswer
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.flow.run_answer import run_answer
from brutal_sql.flow.test_answer_question import PREPARED
from brutal_sql.runtime.answer_hints import ClosestMatch
from brutal_sql.sql import FilledQuery
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

READ = FilledQuery(
    "SELECT id, current_user FROM joins_shop.orders WHERE total_amount < %(limit)s",
    {"limit": 100},
)
WRITE = FilledQuery("DELETE FROM joins_shop.orders")


class Giving:
    """A test Fallback that gives one fixed query."""

    def __init__(self, query: FilledQuery) -> None:
        self.query = query

    def handle(
        self,
        question: str,
        schema: PreparedSchema,
        top_matches: tuple[ClosestMatch, ...],
    ) -> FallbackAnswer:
        return FallbackAnswer(self.query, "test")


def given_by_fallback(query: FilledQuery) -> Answer:
    """Return the answer a refused question gets from a fallback giving query."""
    result = answer_with_operators(
        PREPARED, "what is the weather", 3, min_score=0.99, fallback=Giving(query)
    )
    assert result.status == ANSWERED_BY_FALLBACK and result.fallback is not None
    return result


def order_count(settings: ConnectionSettings) -> int:
    """Count joins_shop.orders as the admin user."""
    with open_connection(settings) as connection:
        return connection.exec_driver_sql(
            "SELECT count(*) FROM joins_shop.orders"
        ).scalar_one()


def test_a_fallback_read_runs_as_the_reader_and_returns_rows(
    reader_settings: ConnectionSettings,  # noqa: F811
) -> None:
    result = given_by_fallback(READ)
    assert result.fallback is not None
    rows = run_answer("joins_shop", result.fallback.query).rows
    assert sorted(row[0] for row in rows) == [10, 11, 12]
    as_reader = all(row[1] == reader_settings.username for row in rows)
    assert as_reader, "the fallback's SQL must run as the read-only user"


def test_a_fallback_write_is_refused_and_changes_nothing(
    reader_settings: ConnectionSettings,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
) -> None:
    result = given_by_fallback(WRITE)
    assert result.fallback is not None
    before = order_count(joins_shop_schema)
    with pytest.raises(RefusedStatementError) as refused:
        run_answer("joins_shop", result.fallback.query)
    assert order_count(joins_shop_schema) == before == 3
    assert_no_credentials(str(refused.value), reader_settings, joins_shop_schema)
