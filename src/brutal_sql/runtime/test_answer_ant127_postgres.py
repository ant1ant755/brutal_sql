"""ANT-127 end to end on joins_shop, with the real model.

Every ticket question gives the rows hand-written SQL gives, or is refused
(cannot_answer); never a wrong answer. Never skipped: start the database
with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.answer_question import ANSWERED, CANNOT_ANSWER
from brutal_sql.flow.answer_question import answer_with_operators as answer
from brutal_sql.flow.prepared_schema import PreparedSchema
from brutal_sql.runtime.test_answer_ant126_postgres import (  # noqa: F401
    S,
    assert_refused,
    by_hand,
    column_of,
    prepared,
)

pytestmark = pytest.mark.postgres

NO_COMPLAINT = f"NOT EXISTS (SELECT 1 FROM {S}.complaints c WHERE c.order_id = o.id)"
ORDERS = f"SELECT o.id FROM {S}.orders o WHERE "
NEVER_ORDERED = (
    f"SELECT p.id FROM {S}.products p WHERE NOT EXISTS (SELECT 1 FROM"
    f" {S}.order_items i WHERE i.product_id = p.id) AND "
)
UNCOMPLAINED_OVER_7 = ORDERS + NO_COMPLAINT + " AND o.total_amount > 7"


@pytest.mark.parametrize(
    ("question", "column", "sql"),
    [
        ("orders with no complaints", "orders.id", ORDERS + NO_COMPLAINT),
        (
            "orders with total amount more than 7 and no complaints",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders with no complaints since January 2026",
            "orders.id",
            ORDERS + NO_COMPLAINT + " AND o.ordered_at >= '2026-01-01'",
        ),
        (
            "orders with no complaints totalling more than 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders without a complaint with total amount over 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders without complaints with total amount more than 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders with no complaints where total amount is more than 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders with no complaints, total amount more than 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders without complaints having total amount more than 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders with no complaints having total amount more than 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "orders with no complaints, where total amount is more than 7",
            "orders.id",
            UNCOMPLAINED_OVER_7,
        ),
        (
            "products without order items with unit price at least 2",
            "products.id",
            NEVER_ORDERED + "p.unit_price >= 2",
        ),
        (
            "customers without orders",
            "customer.id",
            f"SELECT c.id FROM {S}.customer c WHERE NOT EXISTS (SELECT 1 FROM"
            f" {S}.orders o WHERE o.customer_id = c.id)",
        ),
    ],
)
def test_still_wrong_items_give_the_hand_written_rows(
    prepared: PreparedSchema,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    question: str,
    column: str,
    sql: str,
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    expected = by_hand(joins_shop_schema, sql)
    assert sorted(set(column_of(joins_shop_schema, result, column))) == expected


@pytest.mark.parametrize(
    "question",
    [
        "top 3 customers by number of orders",
        "top 2 customers by number of orders",
        "order 10",
        "order 11",
        "orders not in January 2026",
    ],
)
def test_still_wrong_items_without_a_right_version_are_refused(
    prepared: PreparedSchema, question: str  # noqa: F811
) -> None:
    """ "top N customers by number of orders" had only orders counted per
    ordered_at (a group it does not name, order_columns.names_its_group);
    "order 10" filtered total_amount = 10 (where_guards.is_bare_amount);
    "orders not in January 2026" stays an unclear negation."""
    assert_refused(answer(prepared, question), question)


@pytest.mark.parametrize(
    ("question", "column", "sql"),
    [
        (
            "orders with no complaints and total amount no more than 7",
            "orders.id",
            ORDERS + NO_COMPLAINT + " AND o.total_amount <= 7",
        ),
        (
            "products never ordered with unit price no less than 4",
            "products.id",
            NEVER_ORDERED + "p.unit_price >= 4",
        ),
        (
            "orders with order items and total amount not less than 7",
            "orders.id",
            ORDERS + f"EXISTS (SELECT 1 FROM {S}.order_items i WHERE"
            " i.order_id = o.id) AND o.total_amount >= 7",
        ),
        (
            "orders never complained about after January 2026",
            "orders.id",
            ORDERS + NO_COMPLAINT + " AND o.ordered_at >= '2026-02-01'",
        ),
    ],
)
def test_refused_items_are_answered_with_the_hand_written_rows(
    prepared: PreparedSchema,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    question: str,
    column: str,
    sql: str,
) -> None:
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    expected = by_hand(joins_shop_schema, sql)
    assert sorted(set(column_of(joins_shop_schema, result, column))) == expected


def test_a_negated_comparison_with_an_unnamed_exists_stays_refused(
    prepared: PreparedSchema,  # noqa: F811
) -> None:
    """The best version of "orders whose total amount is not more than 7"
    still adds EXISTS order_items, which the question does not name, so it
    is refused (ANT-126 pins this; answer_exists gives FITS, not NAMED)."""
    result = answer(prepared, "orders whose total amount is not more than 7")
    assert_refused(result, "not more than 7")
    assert "negated comparison with EXISTS" in result.reason


@pytest.mark.parametrize(
    "question",
    [
        "customers with more than 1 orders",
        "customers with at least 2 orders",
        "customers with more than 1 total orders",
    ],
)
def test_customer_counts_stay_refused_on_the_ungrouped_candidate(
    prepared: PreparedSchema, question: str  # noqa: F811
) -> None:
    """Retrieval ranks the ungrouped g2 count ("customer, with orders placed
    if any, number of orders") first and no count grouped per customer is
    retrieved; WHERE never filters an ungrouped COUNT, so these stay
    refused."""
    result = answer(prepared, question)
    assert result.status == CANNOT_ANSWER, question
    assert result.versions[0].version.base.candidate.candidate_id.endswith(
        "/g2/r:customer"
    )


@pytest.mark.parametrize(
    "question",
    [
        "customers without complaints",
        "products with no orders",
        "customers with no orders and no complaints",
        "complaints with no order",
    ],
)
def test_no_version_that_fits_the_negation_is_refused(
    prepared: PreparedSchema, question: str  # noqa: F811
) -> None:
    """These were wrong on main (complaint rows, a count of products, or a
    single NOT EXISTS for two negations); no retrieved version fits their
    negation (answer_exists), so they are refused with that reason."""
    result = answer(prepared, question)
    assert_refused(result, question)
    assert "[NOT] EXISTS fits the negation" in result.reason


@pytest.mark.parametrize(
    ("question", "column", "sql"),
    [
        ("orders worth 7", "orders.id", ORDERS + "o.total_amount = 7"),
        ("orders totalling 7", "orders.id", ORDERS + "o.total_amount = 7"),
        ("orders costing 7", "orders.id", ORDERS + "o.total_amount = 7"),
        (
            "products priced 4",
            "products.id",
            f"SELECT p.id FROM {S}.products p WHERE p.unit_price = 4",
        ),
    ],
)
def test_a_number_after_a_measure_verb_still_filters_the_amount(
    prepared: PreparedSchema,  # noqa: F811
    joins_shop_schema: ConnectionSettings,
    question: str,
    column: str,
    sql: str,
) -> None:
    """Review round 1: only a number right after a table name ("order 10")
    is no amount; these keep main's right rows."""
    result = answer(prepared, question)
    assert result.status == ANSWERED, question
    expected = by_hand(joins_shop_schema, sql)
    assert sorted(set(column_of(joins_shop_schema, result, column))) == expected
