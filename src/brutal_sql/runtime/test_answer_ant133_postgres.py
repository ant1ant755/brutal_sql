"""ANT-133 end to end on joins_shop at the Ask page's default caps (3/1/1/1).

"customers who ordered more than 30 days after their previous order" is
answered with the gap taken per customer, and its rows equal hand-written
SQL on the data as is and with tie and exact-30-day rows added in a
transaction that is rolled back. "time since previous holiday" is refused,
and the plain windows main answers are still answered. Never skipped:
start the database with `docker compose up -d`.
"""

from pathlib import Path

import pytest
from sqlalchemy import Connection

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, Answer
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.runtime.operators.test_window_day_gap_sweep_postgres import TIES
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

S = "joins_shop"
GAP = """SELECT id, customer_id FROM (SELECT id, customer_id, EXTRACT(EPOCH FROM
    {date} - LAG({date}) OVER (PARTITION BY customer_id ORDER BY {date}, id))
    / 86400 AS gap FROM joins_shop.{table}) AS t WHERE gap {condition}"""
DAY = "* INTERVAL '1 day'"
MORE_TIES = [
    *TIES,
    f"""INSERT INTO {S}.complaints VALUES
        (1003, 2, NULL, TIMESTAMPTZ '2026-02-01' + 25 {DAY}),
        (1004, 1, NULL, TIMESTAMPTZ '2026-01-07' + 20 {DAY}),
        (1005, 1, NULL, TIMESTAMPTZ '2026-01-07' + 20 {DAY})""",
    f"""INSERT INTO {S}.orders VALUES
        (17, 2, TIMESTAMPTZ '2026-01-01', 1.00),
        (18, 2, TIMESTAMPTZ '2026-03-01', 1.00),
        (19, 2, TIMESTAMPTZ '2026-05-01', 1.00),
        (20, 3, TIMESTAMPTZ '2026-03-17' + 30 {DAY}, 1.00)""",
]
"""TIES plus: a second complaint for Bob (25 days later) and two tied ones
for Alice exactly 20 days after hers (no customer has two complaints as
is); three orders for Bob with two gaps over 30 days (59 and 61), so Bob
qualifies twice; an order for Carol exactly 30 days after her order 16."""
SUBJECT_QUESTIONS = {
    "customers who ordered more than 30 days after their previous order": (
        "orders",
        "> 30",
    ),
    "customers who placed an order at least 30 days after their previous order": (
        "orders",
        ">= 30",
    ),
    "customers who filed a complaint at least 20 days after their previous "
    "complaint": (
        "complaints",
        ">= 20",
    ),
}
REFUSED = [
    "time since previous holiday",
    "orders with time since previous holiday",
    "orders with time since last holiday per customer",
    "orders with time since previous visit",
    "orders with time since previous month",
    "customers from UK who ordered more than 30 days after their previous order",
    "customers who ordered more than 30 days after the previous order",
    "customers who reviewed more than 30 days after their previous order",
]
MAIN_ANSWERED = [
    "orders with time since previous bill",
    "orders with time since previous receipt",
    "orders with time since previous placed order",
    "complaints with time since previous filed complaint",
    "orders with time since last purchase",
    "orders with days since previous date",
]


@pytest.fixture(scope="module")
def prepared(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant133")
    return prepare_schema(
        joins_shop_schema,
        S,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=Caps(3, 1, 1, 1, MAX_CANDIDATES),
        encoder=MiniLMEncoder(),
    )


def answered_customers(connection: Connection, result: Answer) -> list[int]:
    """Run the chosen SQL; return its customer ids in row order, sorted."""
    columns = result.chosen.version.candidate.output_columns
    assert columns == ("customer.id",), "the answer must show customers only"
    query = result.chosen.query
    rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    return sorted(row[0] for row in rows)


def by_hand(connection: Connection, table: str, condition: str) -> list:
    """Return the hand-written (row id, customer id) pairs, sorted."""
    date = "created_at" if table == "complaints" else "ordered_at"
    sql = GAP.format(date=date, table=table, condition=condition)
    return sorted(tuple(row) for row in connection.exec_driver_sql(sql).fetchall())


@pytest.mark.parametrize("question", sorted(SUBJECT_QUESTIONS))
@pytest.mark.parametrize("with_ties", [False, True])
def test_a_subject_with_their_is_answered_per_customer(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    with_ties: bool,
) -> None:
    table, condition = SUBJECT_QUESTIONS[question]
    result = answer(prepared, question)
    assert result.status == ANSWERED
    assert "window" in result.chosen.version.operators
    assert "SELECT DISTINCT" in result.chosen.query.sql
    assert f'PARTITION BY "{table}"."customer_id"' in result.chosen.query.sql
    with open_connection(joins_shop_schema) as connection:
        transaction = connection.begin()
        try:
            for statement in MORE_TIES if with_ties else ():
                connection.exec_driver_sql(statement)
            check_rows(connection, result, table, condition, with_ties)
        finally:
            transaction.rollback()


def check_rows(
    connection: Connection, result: Answer, table: str, condition: str, ties: bool
) -> None:
    """Assert the answer lists each hand-written customer exactly once.

    With the tie rows Bob qualifies twice yet is listed once, and Carol's
    order 20 is exactly 30 days after her order 16: ">= 30" lists Carol,
    "> 30" does not. Without ties no customer has two complaints.
    """
    pairs = by_hand(connection, table, condition)
    expected = sorted({customer for _, customer in pairs})
    assert expected or (table == "complaints" and not ties)
    got = answered_customers(connection, result)
    assert got == expected
    if ties and table == "orders":
        assert sum(customer == 2 for _, customer in pairs) == 2
        assert (3 in got) == ("=" in condition)


@pytest.mark.parametrize("question", REFUSED)
def test_a_word_that_names_nothing_or_a_subject_that_does_not_fit_is_refused(
    prepared: PreparedSchema, question: str
) -> None:
    assert answer(prepared, question).status != ANSWERED


@pytest.mark.parametrize("question", MAIN_ANSWERED)
def test_the_plain_windows_main_answers_are_still_answered(
    prepared: PreparedSchema, question: str
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED
    assert '"days_since_previous"' in result.chosen.query.sql
