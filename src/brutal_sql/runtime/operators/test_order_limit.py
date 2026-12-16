"""Tests for the ORDER BY and LIMIT operator (ANT-98), on a hand-built graph."""

from types import MappingProxyType

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.runtime import OperatorRegistry, extract_values, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators import (
    AggFillOperator,
    OrderLimitOperator,
    WhereOperator,
)
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    FULL_ORDERS,
    shop_graph,
)

OPERATOR = OrderLimitOperator(shop_graph())


def order_parameters(question: str) -> dict[str, object]:
    """Return the order_limit hint of the question, with the question."""
    hint = next(h for h in read_hints(question) if h.operator == "order_limit")
    return {"hint": hint, "question": question}


def make_hint(**parameters: object) -> Hint:
    """Return an order_limit hint with the given parameters and no real words."""
    words = (MatchedWords("the most", 0, 8),)
    return Hint("order_limit", MappingProxyType(parameters), words, "test")


def sorted_lines(candidate: Candidate) -> list[str]:
    """Return the last two SQL lines: the ORDER BY and the FETCH FIRST."""
    return candidate.sql_template.split("\n")[-2:]


def test_latest_2_orders_sorts_by_date_with_ties() -> None:
    ordered = OPERATOR.apply(FULL_ORDERS, order_parameters("latest 2 orders"))
    assert sorted_lines(ordered) == [
        'ORDER BY "orders"."ordered_at" DESC NULLS LAST',
        "FETCH FIRST 2 ROWS WITH TIES",
    ]
    assert ordered.candidate_id == f"{FULL_ORDERS.candidate_id}+order_limit"
    assert ordered.sentence == "orders, with total amount, latest 2 by ordered at."
    assert ordered.output_columns == FULL_ORDERS.output_columns


def test_customer_with_the_most_orders_sorts_by_the_count() -> None:
    parameters = order_parameters("customer with the most orders")
    ordered = OPERATOR.apply(COUNT_BY_CUSTOMER, parameters)
    assert sorted_lines(ordered) == [
        'ORDER BY COUNT(DISTINCT "orders"."id") DESC NULLS LAST',
        "FETCH FIRST 1 ROWS WITH TIES",
    ]
    assert ordered.sentence.endswith(
        "by customer id, with the highest number of orders."
    )


def test_phrases_for_each_kind_of_column() -> None:
    cases = {
        "earliest order": (FULL_ORDERS, "earliest by ordered at"),
        "top 3 orders by total amount": (FULL_ORDERS, "top 3 by total amount"),
        "customer with the fewest orders": (
            COUNT_BY_CUSTOMER,
            "the lowest number of orders",
        ),
        "status with the lowest total amount": (AGG_BY_STATUS, "the lowest total"),
    }
    for question, (candidate, phrase) in cases.items():
        ordered = OPERATOR.apply(candidate, order_parameters(question))
        assert phrase in ordered.sentence, question


def test_bottom_n_phrase_and_explicit_sort_column() -> None:
    hint = make_hint(direction="ASC", n=2, sort_column="agg1")
    ordered = OPERATOR.apply(AGG_BY_STATUS, {"hint": hint})
    assert ordered.sentence.endswith("by status, bottom 2 by total amount.")
    assert sorted_lines(ordered)[0] == (
        'ORDER BY {agg1}("orders"."total_amount") ASC NULLS LAST'
    )
    assert ordered.slots == ("agg1",)


def test_order_hint_from_agg_fill_sorts_the_sum_version() -> None:
    question = "which status spent the most"
    built = AggFillOperator(shop_graph()).apply_all(
        AGG_BY_STATUS, {"question": question}
    )
    summed, version = built[0]
    (hint,) = version.order_hints
    ordered = OPERATOR.apply(summed, {"hint": hint, "question": question})
    assert sorted_lines(ordered)[0] == (
        'ORDER BY SUM("orders"."total_amount") DESC NULLS LAST'
    )
    assert "{agg" not in fill_candidate(ordered).sql


def test_where_then_order_limit_keeps_bound_values() -> None:
    question = "latest 2 orders with total amount more than 100"
    value = extract_values(question, shop_graph())[0]
    where = WhereOperator(shop_graph())
    filtered, values = where.apply_with_values(
        FULL_ORDERS, {"value": value, "question": question}
    )
    ordered, more = OPERATOR.apply_with_values(filtered, order_parameters(question))
    assert more == {}
    assert ordered.value_slots == filtered.value_slots
    filled = fill_candidate(ordered, values=values)
    assert filled.sql.index("WHERE") < filled.sql.index("ORDER BY")
    assert filled.parameters == {"value1": 100}


def test_registry_applies_order_limit() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    parameters = order_parameters("latest 2 orders")
    assert registry.applicable(FULL_ORDERS, parameters) == (OPERATOR,)
    assert registry.apply_if_applicable("order_limit", FULL_ORDERS, parameters)
