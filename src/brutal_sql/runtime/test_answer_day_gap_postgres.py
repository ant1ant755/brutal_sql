"""ANT-122 end to end on joins_shop at the Ask page's default caps (3/1/1/1).

A question in the day-gap form is answered with the gap filtered, and its
rows equal hand-written SQL; phrases that are not the form are refused
rather than answered with the plain gap. Never skipped: start the database
with `docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, Answer
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

S = "joins_shop"
GAP = """SELECT id FROM (SELECT id, EXTRACT(EPOCH FROM ordered_at - LAG(ordered_at)
    OVER ({over}ORDER BY ordered_at, id)) / 86400 AS gap FROM joins_shop.orders)
    AS t WHERE gap {condition}"""
ANSWERED_QUESTIONS = {
    "orders placed more than 30 days after the previous order": ("", "> 30"),
    "orders placed more than 30 days after their previous order per customer": (
        "PARTITION BY customer_id ",
        "> 30",
    ),
    "orders at least 33 days after the previous order": ("", ">= 33"),
    "orders at most 33 days after the previous order": ("", "<= 33"),
}
REFUSED_QUESTIONS = [
    "orders placed more than 30 days after their previous order",
    "orders placed no more than 33 days after the previous order",
    "orders placed more than 3 days after the previous complaint",
    "orders placed more than 5 days after the previous holiday",
    "orders more than 2.5 days after the previous order",
    "orders within 2 days of the previous order",
    "orders of customers from DE at least 2 days after their previous order per "
    "customer",
    "orders of customers from UK placed more than 30 days after their previous "
    "order per customer",
    "orders from UK more than 30 days after the previous order",
    "orders of customer Carol at least 2 days after their previous order per "
    "customer",
]


@pytest.fixture(scope="module")
def prepared(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant122")
    return prepare_schema(
        joins_shop_schema,
        S,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=Caps(3, 1, 1, 1, MAX_CANDIDATES),
        encoder=MiniLMEncoder(),
    )


def order_ids(settings: ConnectionSettings, result: Answer) -> list[int]:
    """Run the chosen SQL; return its orders.id column, sorted."""
    assert result.chosen is not None
    index = result.chosen.version.candidate.output_columns.index("orders.id")
    query = result.chosen.query
    with open_connection(settings) as connection:
        rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    return sorted(row[index] for row in rows)


def by_hand(settings: ConnectionSettings, sql: str) -> list[int]:
    """Return the first column of a hand-written query, sorted."""
    with open_connection(settings) as connection:
        return sorted(row[0] for row in connection.exec_driver_sql(sql).fetchall())


@pytest.mark.parametrize("question", sorted(ANSWERED_QUESTIONS))
def test_the_form_is_answered_with_the_gap_filtered(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings, question: str
) -> None:
    over, condition = ANSWERED_QUESTIONS[question]
    result = answer(prepared, question)
    assert result.status == ANSWERED
    assert "window" in result.chosen.version.operators
    assert '"days_since_previous" ' in result.chosen.query.sql
    expected = by_hand(joins_shop_schema, GAP.format(over=over, condition=condition))
    assert expected
    assert order_ids(joins_shop_schema, result) == expected


@pytest.mark.parametrize("question", REFUSED_QUESTIONS)
def test_a_phrase_that_is_not_the_form_is_refused(
    prepared: PreparedSchema, question: str
) -> None:
    assert answer(prepared, question).status != ANSWERED


def test_a_connector_after_previous_keeps_the_per_customer_gap(
    prepared: PreparedSchema,
) -> None:
    result = answer(prepared, "orders with time since previous for each customer")
    assert result.status == ANSWERED
    assert 'PARTITION BY "orders"."customer_id"' in result.chosen.query.sql


@pytest.mark.parametrize(
    "question",
    [
        "orders with time since previous placed order",
        "complaints with time since previous filed complaint",
        "orders with time since last purchase",
        "orders with days since previous date",
    ],
)
def test_a_plain_window_with_a_word_after_previous_is_answered_as_on_main(
    prepared: PreparedSchema, question: str
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED
    sql = result.chosen.query.sql
    assert '"days_since_previous"' in sql
    assert 'WHERE "windowed"' not in sql
