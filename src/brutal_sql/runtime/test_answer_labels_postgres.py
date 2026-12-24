"""ANT-123 round 3: a date or an enum label before a table keeps its filter.

"January 2026 orders" and "shipped orders" were answered with every row
when the "table named after the value" check also ran for dates and
labels. Rows are compared with hand-written SQL. joins_shop has no enum
column, so the label case runs on a copy, joins_shop_labels, with an
order_status enum; the copy is created for this module and dropped after.
The joins_shop fixture is not changed. Never skipped: start the database
with `docker compose up -d`.
"""

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from brutal_sql.conftest import JOINS_SHOP_DDL, JOINS_SHOP_SCHEMA
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, Answer
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.runtime.test_answer_per_group_postgres import CAPS, prepared, rows_of
from brutal_sql.scoring import MiniLMEncoder

pytestmark = pytest.mark.postgres
__all__ = ["prepared"]
"""The joins_shop prepared schema fixture, reused."""

LABELS = "joins_shop_labels"
LABEL_DDL = [
    f"CREATE TYPE {LABELS}.order_status AS ENUM ('pending', 'shipped')",
    f"ALTER TABLE {LABELS}.orders ADD COLUMN status {LABELS}.order_status",
    f"UPDATE {LABELS}.orders SET status = 'shipped' WHERE id = 10",
    f"UPDATE {LABELS}.orders SET status = 'pending' WHERE id IN (11, 12)",
]
"""Order 10 is shipped; orders 11 and 12 are pending."""
JANUARY = "ordered_at >= '2026-01-01' AND ordered_at < '2026-02-01'"


def column_values(settings: ConnectionSettings, result: Answer, column: str) -> list:
    """Run the chosen SQL; return the sorted values of one output column."""
    assert result.status == ANSWERED and result.chosen is not None
    index = result.chosen.version.candidate.output_columns.index(column)
    query = result.chosen.query
    rows = rows_of(settings, query.sql, query.parameters)
    return sorted(row[index] for row in rows)


def by_hand(settings: ConnectionSettings, sql: str) -> list:
    """Return the first column of a hand-written query, sorted."""
    return sorted(row[0] for row in rows_of(settings, sql, {}))


@pytest.mark.parametrize(
    "question", ["January 2026 orders", "customers with January 2026 orders"]
)
def test_a_date_before_a_table_gives_the_hand_written_rows(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings, question: str
) -> None:
    expected = by_hand(
        joins_shop_schema, f"SELECT ordered_at FROM joins_shop.orders WHERE {JANUARY}"
    )
    assert len(expected) == 1, "only order 10 is from January 2026"
    result = answer(prepared, question)
    assert column_values(joins_shop_schema, result, "orders.ordered_at") == expected


@pytest.fixture(scope="module")
def labels_schema(
    joins_shop_schema: ConnectionSettings,
) -> Iterator[ConnectionSettings]:
    """Create joins_shop_labels (joins_shop plus a status enum), then drop it."""
    settings = dataclasses.replace(joins_shop_schema, schema_name=LABELS)
    statements = [
        statement.replace(JOINS_SHOP_SCHEMA, LABELS) for statement in JOINS_SHOP_DDL
    ]
    engine = create_engine(settings.to_sqlalchemy_url())
    try:
        with engine.begin() as connection:
            for statement in [*statements, *LABEL_DDL]:
                connection.exec_driver_sql(statement)
        yield settings
        with engine.begin() as connection:
            connection.exec_driver_sql(statements[0])
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def labels_prepared(
    labels_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant123_labels")
    annotations = json.loads(ANNOTATIONS_FILE.read_text())
    annotations["schema_name"] = LABELS
    annotations_file = folder / "annotations.json"
    annotations_file.write_text(json.dumps(annotations))
    return prepare_schema(
        labels_schema,
        LABELS,
        annotations_file=annotations_file,
        work_folder=folder,
        caps=CAPS,
        encoder=MiniLMEncoder(),
    )


@pytest.mark.parametrize("label", ["shipped", "pending"])
def test_a_label_before_a_table_gives_the_hand_written_rows(
    labels_prepared: PreparedSchema, labels_schema: ConnectionSettings, label: str
) -> None:
    expected = by_hand(
        labels_schema, f"SELECT id FROM {LABELS}.orders WHERE status = '{label}'"
    )
    assert expected == ([10] if label == "shipped" else [11, 12])
    result = answer(labels_prepared, f"{label} orders")
    assert column_values(labels_schema, result, "orders.id") == expected


@pytest.mark.parametrize(
    ("question", "amount"),
    [("$7 orders", "7.00"), ("7.50 orders", "7.50"), ("7.00 orders", "7.00")],
)
def test_money_before_a_table_gives_the_hand_written_rows(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    amount: str,
) -> None:
    """Money never counts rows, so the amount keeps its filter."""
    expected = by_hand(
        joins_shop_schema,
        f"SELECT id FROM joins_shop.orders WHERE total_amount = {amount}",
    )
    assert len(expected) == 1, "one order has each amount"
    result = answer(prepared, question)
    assert column_values(joins_shop_schema, result, "orders.id") == expected
