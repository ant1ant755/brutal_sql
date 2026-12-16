"""ORDER BY sorts only by what the question names, and huge N (ANT-98 review)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import OperatorError, OperatorRegistry
from brutal_sql.runtime.operators import OrderLimitOperator, WhereOperator
from brutal_sql.runtime.operators.test_order_columns import sort_name
from brutal_sql.runtime.operators.test_order_limit import (
    OPERATOR,
    make_hint,
    order_parameters,
)
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    FULL_ORDERS,
    shop_graph,
)

HUGE = 99999999999999999999
CUSTOMERS_BY_NAME = Candidate(
    candidate_id="customer+orders[]/g7/r:customer",
    sentence="customer placed orders, number of customer, by name.",
    sql_template='SELECT "customer"."name", COUNT(DISTINCT "customer"."id") AS '
    '"count_customer"\nFROM "shop"."customer" AS "customer"\n'
    'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = "customer"."id"'
    '\nGROUP BY "customer"."name"',
    slots=(),
    tree_key="customer+orders[]",
    shape_id="customer+orders[]/g7",
    output_columns=("customer.name", "count_customer"),
)


def test_huge_n_from_the_question_does_not_apply() -> None:
    parameters = order_parameters(f"top {HUGE} orders by total amount")
    assert OPERATOR.applies_to(FULL_ORDERS, parameters) is False
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.apply(FULL_ORDERS, parameters)


def test_huge_n_leaves_the_registry_working_for_other_operators() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    registry.register(WhereOperator(shop_graph()))
    assert registry.applicable(FULL_ORDERS, order_parameters(f"top {HUGE}")) == ()
    hint = make_hint(direction="DESC", n=HUGE, sort_column="agg1")
    assert registry.applicable(AGG_BY_STATUS, {"hint": hint}) == ()


def test_most_orders_does_not_sort_a_count_of_customers() -> None:
    question = "customer with the most orders"
    assert sort_name(CUSTOMERS_BY_NAME, question) is None
    assert OPERATOR.applies_to(CUSTOMERS_BY_NAME, order_parameters(question)) is False


def test_a_named_count_of_customers_is_sorted() -> None:
    question = "names with the most customer"
    ordered = OPERATOR.apply(CUSTOMERS_BY_NAME, order_parameters(question))
    assert ordered.sql_template.split("\n")[-2] == (
        'ORDER BY COUNT(DISTINCT "customer"."id") DESC NULLS LAST'
    )
    assert ordered.sentence.endswith("with the highest number of customer.")


def test_an_unnamed_aggregate_is_not_guessed() -> None:
    assert sort_name(COUNT_BY_CUSTOMER, "customer id with the most") is None
    assert sort_name(AGG_BY_STATUS, "status with the most") is None
    hint = make_hint(direction="DESC")
    assert OPERATOR.applies_to(COUNT_BY_CUSTOMER, {"hint": hint}) is False


def test_a_measure_named_nearer_than_the_aggregate_wins_over_it() -> None:
    question = "status with the highest discount and total amount"
    assert sort_name(AGG_BY_STATUS, question) is None
    assert sort_name(AGG_BY_STATUS, "status with the highest total amount") == "agg1"


def test_by_a_named_measure_wins_over_date_wording() -> None:
    first = OPERATOR.apply(
        FULL_ORDERS, order_parameters("first 3 orders by total amount")
    )
    assert first.sql_template.split("\n")[-2] == (
        'ORDER BY "orders"."total_amount" ASC NULLS LAST'
    )
    assert sort_name(FULL_ORDERS, "last 2 orders by total amount") == (
        "orders.total_amount"
    )
    assert sort_name(FULL_ORDERS, "latest 2 orders by customer") == (
        "orders.ordered_at"
    )


def test_huge_n_with_the_wrong_type_still_raises() -> None:
    operator = OrderLimitOperator(shop_graph())
    with pytest.raises(OperatorError, match="n must be a whole number"):
        operator.applies_to(FULL_ORDERS, {"hint": make_hint(direction="DESC", n=-HUGE)})
    with pytest.raises(OperatorError, match="n must be a whole number"):
        operator.applies_to(FULL_ORDERS, {"hint": make_hint(direction="DESC", n=1e30)})


def test_an_aggregate_named_after_by_is_sorted() -> None:
    question = "top 3 customer by number of orders"
    assert sort_name(COUNT_BY_CUSTOMER, question) == "count_orders"
    assert sort_name(CUSTOMERS_BY_NAME, question) is None
