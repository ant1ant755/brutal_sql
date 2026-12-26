"""ANT-130 end to end on joins_shop: ties, hint words, groups that may be NULL.

Every answer's SQL is also run with extra rows added inside a rolled-back
transaction (ADDED_ROWS): a third, older order for customer 1, an order of
customer 3 tied with order 12 on ordered_at, and two more complaints on
order 10. On the base rows "latest 2 orders per customer" is every order,
so only the added rows tell a real ranking apart. Never skipped: start the
database with `docker compose up -d`.
"""

from pathlib import Path

import pytest

from brutal_sql.candidates import Caps
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER, Answer
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema, prepare_schema
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.flow.test_golden_count_postgres import ANNOTATIONS_FILE
from brutal_sql.runtime.answer_groups import is_ungrouped_aggregate
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

S = "joins_shop"
ADDED_ROWS = (
    f"INSERT INTO {S}.orders VALUES (13, 1, '2025-12-01', 3.00), "
    "(14, 3, '2026-03-15', 5.00)",
    f"INSERT INTO {S}.complaints VALUES (1002, 1, 10, '2026-01-09'), "
    "(1003, 1, 10, '2026-01-08')",
)
LATEST = f"""SELECT id FROM (SELECT o.id, ROW_NUMBER() OVER (PARTITION BY
    o.customer_id ORDER BY o.ordered_at DESC, o.id) AS rn FROM {S}.orders AS o)
    AS t WHERE rn <= {{n}}"""
AMOUNTS = f"""SELECT total_amount FROM (SELECT o.total_amount, ROW_NUMBER() OVER
    (PARTITION BY o.customer_id ORDER BY o.ordered_at DESC, o.id) AS rn
    FROM {S}.orders AS o) AS t WHERE rn <= {{n}}"""
COMPLAINTS = f"""SELECT id FROM (SELECT c.id, ROW_NUMBER() OVER (PARTITION BY
    c.order_id ORDER BY c.created_at {{direction}}, c.id) AS rn
    FROM {S}.complaints AS c WHERE c.order_id IS NOT NULL) AS t WHERE rn <= {{n}}"""


def prepared_at(
    settings: ConnectionSettings, folder: Path, caps: tuple[int, int, int, int]
) -> PreparedSchema:
    """Return joins_shop prepared at caps, with its annotations."""
    return prepare_schema(
        settings,
        S,
        annotations_file=ANNOTATIONS_FILE,
        work_folder=folder,
        caps=Caps(*caps, MAX_CANDIDATES),
        encoder=MiniLMEncoder(),
    )


@pytest.fixture(scope="module", params=[(3, 1, 1, 1), (3, 2, 1, 1)], ids=str)
def prepared(
    request: pytest.FixtureRequest,
    joins_shop_schema: ConnectionSettings,
    tmp_path_factory: pytest.TempPathFactory,
) -> PreparedSchema:
    """joins_shop at the Ask page's default caps and at the tests' 3/2/1/1."""
    folder = tmp_path_factory.mktemp("ant130")
    return prepared_at(joins_shop_schema, folder, request.param)


def with_added_rows(
    settings: ConnectionSettings, result: Answer, column: str, sql: str
) -> tuple[list[object], list[object]]:
    """Return the answer's column and the hand-written sql's first column,
    both sorted, run with ADDED_ROWS in a transaction that is rolled back."""
    assert result.chosen is not None
    index = result.chosen.version.candidate.output_columns.index(column)
    query = result.chosen.query
    with open_connection(settings) as connection:
        for statement in ADDED_ROWS:
            connection.exec_driver_sql(statement)
        rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
        expected = connection.exec_driver_sql(sql).fetchall()
        connection.rollback()
    return sorted(row[index] for row in rows), sorted(row[0] for row in expected)


@pytest.mark.parametrize(
    ("question", "n"),
    [
        ("latest order per customer", 1),
        ("most recent order per customer", 1),
        ("latest 2 orders per customer", 2),
    ],
)
def test_tied_orders_are_always_broken_by_the_key(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    n: int,
) -> None:
    """Order 14 ties order 12 on ordered_at: the lower id comes first."""
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    got, expected = with_added_rows(
        joins_shop_schema, result, "orders.id", LATEST.format(n=n)
    )
    assert got == expected, question
    assert result.chosen is not None
    assert '"orders"."id" ASC) AS "rn"' in result.chosen.query.sql


def test_latest_order_for_every_customer_has_no_null_customer_row(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    """main kept Bob, who has no order, as a NULL row of a LEFT JOIN."""
    result = answer(prepared, "latest 1 order for every customer")
    assert result.status == ANSWERED
    got, expected = with_added_rows(
        joins_shop_schema, result, "orders.id", LATEST.format(n=1)
    )
    assert got == expected == [11, 12]


@pytest.mark.parametrize(
    "question",
    [
        "latest 2 orders spent per customer",
        "latest 2 orders per customer spent",
        "most recent 2 orders spent per customers",
        "latest 2 orders cost per customer",
        "latest 2 orders value per customer",
        "latest 2 orders per customer worth",
        "latest order per customer with its cost",
        "latest 2 total orders per customer",
    ],
)
def test_a_question_asking_how_much_is_refused_or_shows_the_amount(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings, question: str
) -> None:
    """Never the orders without total_amount (main: "spent" at 3/1/1/1)."""
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        return
    n = 1 if question.startswith("latest order") else 2
    got, expected = with_added_rows(
        joins_shop_schema, result, "orders.total_amount", AMOUNTS.format(n=n)
    )
    assert got == expected, question


@pytest.mark.parametrize(
    ("question", "direction", "n"),
    [
        ("last 2 complaints per order", "DESC", 2),
        ("last 2 complaint per orders", "DESC", 2),
        ("latest complaint per order", "DESC", 1),
        ("first complaint per order", "ASC", 1),
    ],
)
def test_complaints_per_order_are_refused_or_ranked_by_their_own_date(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    direction: str,
    n: int,
) -> None:
    """complaints.order_id is nullable (complaint 1001 has no order), and
    main ranked by the order's date, shared by every complaint of it."""
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        return
    hand = COMPLAINTS.format(direction=direction, n=n)
    got, expected = with_added_rows(joins_shop_schema, result, "complaints.id", hand)
    assert got == expected, question


@pytest.mark.parametrize(
    "question",
    [
        "running total of quantity per customer",
        "days between each order and the customer's previous order",
        "latest 2 orders per customer placed in 2026",
        "latest order per customer that has order items",
        "latest 2 orders per customer name",
        "last 2 complaints per order",
    ],
)
def test_the_tickets_questions_the_pipeline_cannot_read_are_refused(
    prepared: PreparedSchema, question: str
) -> None:
    """Each needs a candidate the operator only accepts after a WHERE or
    AGG fill, a joined table or a filter the deeper path never applies."""
    assert answer(prepared, question).status == CANNOT_ANSWER, question


@pytest.mark.parametrize(
    ("question", "column"),
    [
        ("latest total amount per customer", "orders.total_amount"),
        ("latest order amount per customer", "orders.total_amount"),
        ("how much did each customer spend on their latest order", None),
        ("number of orders per customer", None),
        ("total quantity per product", None),
    ],
)
def test_a_per_group_question_is_never_one_ungrouped_number(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    column: str | None,
) -> None:
    """main answered these with one MAX / COUNT / SUM over all rows (or,
    at 3/2/1/1, kept Bob's NULL row); now refused, or each customer's
    latest amount."""
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        assert result.reason is not None
        return
    assert result.chosen is not None and column is not None, question
    assert not is_ungrouped_aggregate(result.chosen.version), question
    got, expected = with_added_rows(
        joins_shop_schema, result, column, AMOUNTS.format(n=1)
    )
    assert got == expected, question


@pytest.mark.parametrize(
    "question", ["average total amount per order", "average quantity per order item"]
)
def test_an_average_per_row_of_the_named_table_is_still_answered(
    prepared: PreparedSchema, question: str
) -> None:
    """AVG of the orders' (order items') own column is the average per order
    (order item): one number by design."""
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    assert result.chosen is not None
    assert result.chosen.query.sql.startswith("SELECT AVG(")
