"""ANT-123: "earliest order per customer" is one order per customer, never one
order overall."""

import pytest

from brutal_sql.runtime import OperatorError, read_hints
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators import OrderLimitOperator, TopNPerGroupOperator
from brutal_sql.runtime.operators.each_words import (
    asks_per_group,
    each_phrases,
    has_no_row_count,
    one_per_group_hint,
)
from brutal_sql.runtime.operators.test_where import orders_candidate, shop_graph
from brutal_sql.runtime.pipeline_hints import stage_hints

ORDERS = orders_candidate("id", "customer_id", "ordered_at", "total_amount")
EARLIEST = "earliest order per customer"


def order_hint(question: str) -> Hint:
    """Return the question's order_limit hint."""
    return next(h for h in read_hints(question) if h.operator == "order_limit")


def test_each_phrases_finds_every_per_x_phrase() -> None:
    found = each_phrases("orders per customer and each product for every store")
    assert [(word, phrase.text) for word, phrase in found] == [
        ("customer", "per customer"),
        ("product", "each product"),
        ("store", "for every store"),
    ]


def test_each_phrases_finds_nothing_in_near_misses() -> None:
    for question in ("earliest order", "per the customer", "expert customer", ""):
        assert each_phrases(question) == [], question


def test_each_phrases_rejects_a_question_that_is_not_text() -> None:
    with pytest.raises(OperatorError, match="question must be a string"):
        each_phrases(3)  # type: ignore[arg-type]


def test_has_no_row_count_only_for_order_limit_without_n() -> None:
    assert has_no_row_count(order_hint(EARLIEST))
    assert not has_no_row_count(order_hint("latest 2 orders per customer"))
    assert not has_no_row_count(order_hint("the most orders per customer"))
    agg = next(h for h in read_hints(EARLIEST) if h.operator == "agg_fill")
    assert not has_no_row_count(agg)


def test_asks_per_group_needs_both_a_superlative_and_per_x() -> None:
    assert asks_per_group(order_hint(EARLIEST), EARLIEST)
    assert asks_per_group(
        order_hint("latest order for each customer"), "latest order for each customer"
    )
    assert not asks_per_group(order_hint("earliest order"), "earliest order")
    assert not asks_per_group(order_hint(EARLIEST), None)
    latest_2 = "latest 2 orders per customer"
    assert not asks_per_group(order_hint(latest_2), latest_2)


def test_one_per_group_hint_reads_n_1_per_customer() -> None:
    hint = one_per_group_hint(EARLIEST, order_hint(EARLIEST))
    assert hint is not None and hint.operator == "top_n_per_group"
    assert dict(hint.parameters) == {"direction": "ASC", "partition": "customer"}
    assert hint.matched_text == ("earliest", "per customer")
    assert hint.rule == "lowest+each"


def test_one_per_group_hint_takes_the_nearest_phrase() -> None:
    question = "per store, the latest order per customer"
    hint = one_per_group_hint(question, order_hint(question))
    assert hint is not None and hint.parameters["partition"] == "customer"
    assert hint.parameters["direction"] == "DESC"


def test_one_per_group_hint_is_none_otherwise() -> None:
    assert one_per_group_hint("earliest order", order_hint("earliest order")) is None
    latest_2 = "latest 2 orders per customer"
    assert one_per_group_hint(latest_2, order_hint(latest_2)) is None


def test_the_pipeline_routes_the_hint_to_top_n_per_group() -> None:
    routed = stage_hints(EARLIEST, read_hints(EARLIEST))
    (hint,) = routed["top_n_per_group"]
    assert dict(hint.parameters) == {"direction": "ASC", "partition": "customer"}
    assert "top_n_per_group" not in stage_hints(
        "earliest order", read_hints("earliest order")
    )


def test_order_limit_does_not_apply_to_a_per_x_question() -> None:
    operator = OrderLimitOperator(shop_graph())
    parameters = {"hint": order_hint(EARLIEST), "question": EARLIEST}
    assert not operator.applies_to(ORDERS, parameters)
    plain = {"hint": order_hint("earliest order"), "question": "earliest order"}
    assert operator.applies_to(ORDERS, plain)
    unknown = {"hint": order_hint(EARLIEST)}
    assert operator.applies_to(ORDERS, unknown)


def test_top_n_per_group_ranks_one_order_per_customer() -> None:
    hint = one_per_group_hint(EARLIEST, order_hint(EARLIEST))
    operator = TopNPerGroupOperator(shop_graph())
    ranked, values = operator.apply_with_values(
        ORDERS, {"hint": hint, "question": EARLIEST}
    )
    assert 'PARTITION BY "orders"."customer_id"' in ranked.sql_template
    assert 'ORDER BY "orders"."ordered_at" ASC' in ranked.sql_template
    assert values == {"value1": 1}
    assert ranked.sentence.endswith("earliest 1 per customer.")
