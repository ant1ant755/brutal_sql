"""ANT-126 end to end on joins_shop, with the real model.

Every question is answered with the rows hand-written SQL gives, or refused
(cannot_answer); never a wrong answer. Never skipped: start the database
with `docker compose up -d`.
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
from brutal_sql.scoring import MiniLMEncoder
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

S = "joins_shop"
CAPS = Caps(3, 2, 1, 1, MAX_CANDIDATES)
CUSTOMERS_WITH = f"""SELECT c.id FROM {S}.customer c LEFT JOIN {S}.orders o
    ON o.customer_id = c.id GROUP BY c.id HAVING COUNT(o.id) {{condition}}"""


@pytest.fixture(scope="module")
def prepared(
    joins_shop_schema: ConnectionSettings, tmp_path_factory: pytest.TempPathFactory
) -> PreparedSchema:
    folder: Path = tmp_path_factory.mktemp("ant126")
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


def column_of(settings: ConnectionSettings, result: Answer, column: str) -> list:
    """Run the chosen SQL; return one output column, sorted."""
    assert result.chosen is not None
    index = result.chosen.version.candidate.output_columns.index(column)
    query = result.chosen.query
    return sorted(row[index] for row in rows_of(settings, query.sql, query.parameters))


def by_hand(settings: ConnectionSettings, sql: str) -> list:
    """Return the first column of a hand-written query, sorted."""
    return sorted(row[0] for row in rows_of(settings, sql, {}))


def assert_refused(result: Answer, question: str) -> None:
    """Assert the question is cannot_answer, with no SQL to run."""
    assert result.status == CANNOT_ANSWER, question
    assert result.chosen is None, question


@pytest.mark.parametrize(
    "question",
    ["7 orders", "more than 7 orders", "show 2 orders", "show 7 orders", "2 orders"],
)
def test_a_bare_number_of_a_table_is_refused(
    prepared: PreparedSchema, question: str
) -> None:
    """No hand-written SQL answers "7 orders": never a whole-table COUNT."""
    assert_refused(answer(prepared, question), question)


@pytest.mark.parametrize(
    ("question", "condition"),
    [
        ("customers with more than 1 total orders", "> 1"),
        ("customers with more than 1 orders", "> 1"),
        ("customers with at least 2 orders", ">= 2"),
        ("customers with no more than 1 orders", "<= 1"),
        ("customers whose orders are more than 1", "> 1"),
    ],
)
def test_customers_by_their_number_of_orders_are_right_or_refused(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    condition: str,
) -> None:
    result = answer(prepared, question)
    if result.status == CANNOT_ANSWER:
        assert result.chosen is None
        return
    expected = by_hand(joins_shop_schema, CUSTOMERS_WITH.format(condition=condition))
    assert column_of(joins_shop_schema, result, "customer.id") == expected, question


@pytest.mark.parametrize(
    ("question", "condition"),
    [
        ("orders with total amount no more than 7", "<= 7"),
        ("orders with total amount not more than 7", "<= 7"),
        ("orders with total amount no less than 7.5", ">= 7.5"),
        ("orders with total amount no fewer than 7", ">= 7"),
        ("orders with total amount more than 7", "> 7"),
        ("orders with total amount over 2024", "> 2024"),
        ("orders whose total amount is not more than 7", "<= 7"),
        ("orders whose total amount is no more than 7", "<= 7"),
        ("orders where total amount is not more than 7", "<= 7"),
        ("orders whose total amount is not less than 7", ">= 7"),
    ],
)
def test_negated_comparisons_give_the_hand_written_rows(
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
    assert column_of(joins_shop_schema, result, "orders.id") == expected, question


@pytest.mark.parametrize(
    "question",
    [
        "orders that are not in any way over 7",
        "orders with total amount not at all much over 7",
        "orders not after January 2026",
        "orders not placed after January 2026",
        "orders that never had a total amount of at least 7",
        "orders not in January 2026",
        "orders over 2024",
    ],
)
def test_a_far_negation_or_a_bare_year_is_refused(
    prepared: PreparedSchema, question: str
) -> None:
    assert_refused(answer(prepared, question), question)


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


@pytest.mark.parametrize(
    "question", ["latest order per customer", "first order per customer"]
)
def test_latest_and_first_order_per_customer_are_refused(
    prepared: PreparedSchema, question: str
) -> None:
    """Item 3: retrieval brings back no plain orders candidate with
    ordered_at for these, so no per-customer version exists; the overall
    latest (first) order must never be the answer."""
    assert_refused(answer(prepared, question), question)


def test_the_app_graph_has_no_derived_count_nodes(prepared: PreparedSchema) -> None:
    """Item 4: count-noun and tie rules need derived nodes; the app graph
    has none, so count questions go through HAVING COUNT, which needs its
    group named (where_guards), or are refused."""
    assert prepared.graph.nodes
    assert all(node.derived_from is None for node in prepared.graph.nodes)


@pytest.mark.parametrize(
    "question",
    [
        "customers with orders more than 1",
        "customers with more than 1 placed orders",
        "orders with more than 1 order items",
        "orders with more than 1 complaints",
        "products with more than 1 order items",
        "customers with more than 1 complaints",
    ],
)
def test_count_noun_phrasings_without_derived_nodes_are_refused(
    prepared: PreparedSchema, question: str
) -> None:
    """Item 4: with no derived count nodes and no grouped COUNT retrieved
    for these, the ANT-118/ANT-123 phrasings are refused, never a
    whole-table count."""
    assert_refused(answer(prepared, question), question)


def test_a_named_group_count_gives_the_hand_written_rows(
    prepared: PreparedSchema, joins_shop_schema: ConnectionSettings
) -> None:
    """Item 4: where a grouped COUNT is retrieved, the group-named rule
    filters it and the rows match hand-written SQL."""
    result = answer(prepared, "customers whose orders are more than 1")
    assert result.status == ANSWERED
    expected = by_hand(joins_shop_schema, CUSTOMERS_WITH.format(condition="> 1"))
    assert expected == [1]
    assert column_of(joins_shop_schema, result, "customer.id") == expected


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("orders with total amount under 7", [12]),
        ("January 2026 orders", [10]),
        ("$7 orders", [10]),
        ("7.50 orders", [11]),
        ("orders with total amount not over 7", [10, 12]),
        ("earliest 3 orders", [10, 11, 12]),
        ("earliest order per customer", [10, 12]),
        ("total amount over 100 for orders", []),
    ],
)
def test_must_keep_questions_still_give_their_rows(
    prepared: PreparedSchema,
    joins_shop_schema: ConnectionSettings,
    question: str,
    expected: list[int],
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    assert column_of(joins_shop_schema, result, "orders.id") == expected, question
