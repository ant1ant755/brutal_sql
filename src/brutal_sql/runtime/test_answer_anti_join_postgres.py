"""ANT-126 end to end on joins_shop: a negation of a table ("no
complaints", "never ordered") is an anti-join, and the filter after it is
kept. Every question gives the rows of hand-written SQL. Never skipped:
start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.runtime.test_answer_ant126_postgres import CAPS, S, by_hand, column_of
from brutal_sql.scoring import MiniLMEncoder

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def prepared(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant126_anti_join")
    return prepare_schema(
        joins_shop_schema,
        S,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=CAPS,
        encoder=MiniLMEncoder(),
    )


NO_COMPLAINT = f"NOT EXISTS (SELECT 1 FROM {S}.complaints c WHERE c.order_id = o.id)"
UNCOMPLAINED = f"SELECT o.id FROM {S}.orders o WHERE {NO_COMPLAINT} AND "


NEVER_ORDERED = (
    f"SELECT p.id FROM {S}.products p WHERE NOT EXISTS (SELECT 1 FROM"
    f" {S}.order_items i WHERE i.product_id = p.id) AND "
)
AFTER_JANUARY = UNCOMPLAINED + "o.ordered_at >= '2026-02-01'"


@pytest.mark.parametrize(
    ("question", "sql"),
    [
        (
            "orders with no complaints and total amount more than 7",
            UNCOMPLAINED + "o.total_amount > 7",
        ),
        (
            "orders that have no complaints with total amount more than 7",
            UNCOMPLAINED + "o.total_amount > 7",
        ),
        (
            "orders without complaints and total amount more than 7",
            UNCOMPLAINED + "o.total_amount > 7",
        ),
        (
            "orders with no complaints with total amount at least 7",
            UNCOMPLAINED + "o.total_amount >= 7",
        ),
        ("orders with no complaints placed after January 2026", AFTER_JANUARY),
        (
            "products never ordered with unit price more than 2",
            NEVER_ORDERED + "p.unit_price > 2",
        ),
        ("orders with no complaints after January 2026", AFTER_JANUARY),
        ("orders without complaints after January 2026", AFTER_JANUARY),
        ("orders with no complaint after January 2026", AFTER_JANUARY),
        (
            "orders with no complaints before February 2026",
            UNCOMPLAINED + "o.ordered_at < '2026-02-01'",
        ),
        ("orders with no complaints made after January 2026", AFTER_JANUARY),
        ("orders with no complaints dated after January 2026", AFTER_JANUARY),
        ("orders with no complaints ordered after January 2026", AFTER_JANUARY),
        ("orders with no complaints from after January 2026", AFTER_JANUARY),
        (
            "products never ordered priced more than 2",
            NEVER_ORDERED + "p.unit_price > 2",
        ),
        (
            "products not ordered having unit price over 2",
            NEVER_ORDERED + "p.unit_price > 2",
        ),
        (
            "products with no order items priced more than 2",
            NEVER_ORDERED + "p.unit_price > 2",
        ),
        ("orders without any complaints after January 2026", AFTER_JANUARY),
    ],
)
def test_an_anti_join_before_a_filter_gives_the_hand_written_rows(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    sql: str,
) -> None:
    """A negation of a table ("no complaints", "never ordered") is an
    anti-join, not a negated comparison: these keep main's right rows."""
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    column = "products.id" if question.startswith("products") else "orders.id"
    expected = by_hand(joins_shop_schema, sql)
    assert column_of(joins_shop_schema, result, column) == expected, question
