"""ANT-123 end to end on joins_shop, with the real model.

"earliest order per customer" gives one order per customer, as hand-written
ROW_NUMBER SQL does, and never the single earliest order overall; "over" and
"under" bind ">" and "<". Never skipped: start the database with
`docker compose up -d`.
"""

import re
from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER, Answer
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

S = "joins_shop"
CAPS = Caps(3, 2, 1, 1, MAX_CANDIDATES)
FIRST_PER_CUSTOMER = f"""SELECT id FROM (SELECT o.id, ROW_NUMBER() OVER (
    PARTITION BY o.customer_id ORDER BY o.ordered_at {{direction}}) AS rn
    FROM {S}.orders AS o) AS t WHERE rn = 1"""
OVERALL_EARLIEST = f"SELECT id FROM {S}.orders ORDER BY ordered_at LIMIT 1"


@pytest.fixture(scope="module")
def prepared(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant123")
    return prepare_schema(
        joins_shop_schema,
        S,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=CAPS,
        encoder=MiniLMEncoder(),
    )


def rows_of(settings: ConnectionSettings, sql: str, parameters: dict) -> list[tuple]:
    """Run sql on joins_shop and return its rows."""
    with open_connection(settings) as connection:
        return connection.exec_driver_sql(sql, parameters).fetchall()


def order_ids(settings: ConnectionSettings, result: Answer) -> list[int]:
    """Run the chosen SQL; return its orders.id column, sorted."""
    assert result.chosen is not None
    columns = result.chosen.version.candidate.output_columns
    index = columns.index("orders.id")
    query = result.chosen.query
    return sorted(row[index] for row in rows_of(settings, query.sql, query.parameters))


def by_hand(settings: ConnectionSettings, sql: str) -> list[int]:
    """Return the first column of a hand-written query, sorted."""
    return sorted(row[0] for row in rows_of(settings, sql, {}))


def test_earliest_order_per_customer_is_one_order_per_customer(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    result = answer(prepared, "earliest order per customer")
    assert result.status == ANSWERED
    expected = by_hand(joins_shop_schema, FIRST_PER_CUSTOMER.format(direction="ASC"))
    assert expected == [10, 12]
    assert order_ids(joins_shop_schema, result) == expected
    assert expected != by_hand(joins_shop_schema, OVERALL_EARLIEST)


@pytest.mark.parametrize(
    ("question", "direction"),
    [
        ("latest order per customer", "DESC"),
        ("first order per customer", "ASC"),
        ("earliest order for each customer", "ASC"),
    ],
)
def test_other_per_group_superlatives_are_per_customer_or_refused(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    direction: str,
) -> None:
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        assert result.chosen is None
        return
    expected = by_hand(
        joins_shop_schema, FIRST_PER_CUSTOMER.format(direction=direction)
    )
    assert order_ids(joins_shop_schema, result) == expected


@pytest.mark.parametrize(
    ("question", "condition"),
    [
        ("orders with total amount over 7", "> 7"),
        ("orders with total amount above 7", "> 7"),
        ("orders with total amount more than 7", "> 7"),
        ("orders with total amount under 7", "< 7"),
        ("orders with total amount below 7", "< 7"),
        ("orders with total amount less than 7", "< 7"),
        ("orders with total amount not over 7", "<= 7"),
        ("orders with total amount isn't over 7", "<= 7"),
        ("orders with total amount never over 7", "<= 7"),
        ("orders with total amount not  over 7", "<= 7"),
        ("orders with total amount not under 7", ">= 7"),
    ],
)
def test_comparison_words_give_the_hand_written_rows(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    condition: str,
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    expected = by_hand(
        joins_shop_schema, f"SELECT id FROM {S}.orders WHERE total_amount {condition}"
    )
    assert order_ids(joins_shop_schema, result) == expected, question


def test_under_is_answered_exactly_as_less_than(prepared: PreparedSchema) -> None:
    under = answer(prepared, "orders with total amount under 7")
    less = answer(prepared, "orders with total amount less than 7")
    assert under.chosen is not None and less.chosen is not None
    assert under.chosen.query == less.chosen.query


@pytest.mark.parametrize(
    "question",
    [
        "orders with total amount not much over 7",
        "orders with total amount isn't really under 7",
    ],
)
def test_an_unclear_negation_is_refused(
    prepared: PreparedSchema, question: str
) -> None:
    result = answer(prepared, question)
    assert result.status == CANNOT_ANSWER
    assert result.chosen is None


def test_a_count_of_orders_never_filters_total_amount(prepared: PreparedSchema) -> None:
    """The prepared graph has no derived count nodes, so "1 total orders"
    cannot be a count slot here; it must not become total_amount > 1."""
    for question in (
        "customers with more than 1 total orders",
        "customers with more than 1 placed orders",
        "customers with more than 1 orders",
    ):
        result = answer(prepared, question)
        if result.chosen is None:
            continue
        sql = result.chosen.query.sql
        assert not re.search(r'"total_amount"\)? >', sql), question


def test_correctly_answered_questions_still_are(prepared: PreparedSchema) -> None:
    for question, fetch in (
        ("latest 5 orders", "FETCH FIRST 5 ROWS"),
        ("earliest 3 orders", "FETCH FIRST 3 ROWS"),
        ("earliest order", "FETCH FIRST 1 ROWS"),
    ):
        result = answer(prepared, question)
        assert result.status == ANSWERED, question
        assert result.chosen is not None and fetch in result.chosen.query.sql
