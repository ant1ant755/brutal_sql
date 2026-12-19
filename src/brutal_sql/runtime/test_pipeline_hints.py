"""Tests for routing hints and values to the pipeline's stages (ANT-105)."""

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operators.test_where import shop_graph
from brutal_sql.runtime.pipeline_hints import (
    asks_for_previous_row,
    stage_hints,
    value_words,
    where_steps,
    window_values,
)
from brutal_sql.runtime.value_model import ValueKind

GRAPH = shop_graph()


def routed(question: str) -> dict[str, list[dict[str, object]]]:
    """Return each operator's hint parameters for the question."""
    return {
        operator: [dict(hint.parameters) for hint in hints]
        for operator, hints in stage_hints(question, read_hints(question)).items()
    }


def steps_of(question: str) -> list[list[object]]:
    """Return the values of each WHERE step of the question."""
    hints = read_hints(question)
    windows = stage_hints(question, hints).get("window", ())
    values = extract_values(question, GRAPH, hints)
    return [
        [value.value for value in step]
        for step in where_steps(question, values, windows)
    ]


def test_the_most_is_read_as_max_and_as_order_by() -> None:
    hints = routed("the customer with the most orders")
    assert hints["agg_fill"] == [{"function": "MAX"}]
    assert hints["order_limit"] == [{"direction": "DESC", "n": 1}]
    assert hints["compare_overall"] == [{"comparison": "=", "function": "MAX"}]


def test_top_3_gives_no_extreme_reading() -> None:
    assert "compare_overall" not in routed("top 3 orders by total amount")


def test_derived_hints_are_added_for_their_operators() -> None:
    assert routed("what % of orders got a complaint")["ratio"] == [{"percent": True}]
    assert routed("orders above the customer's average amount")["compare_group"] == [
        {"comparison": ">", "function": "AVG", "partition": "customer"}
    ]
    window = routed("days between each order and the customer's previous order")
    assert {"kind": "previous", "partition": "customer"} in window["window"]
    column = routed("employee with salary greater than managers salary")
    assert column["compare_group"] == [{"comparison": ">"}]


def test_the_same_hint_is_listed_once() -> None:
    question = "orders and the customer's previous order"
    hints = read_hints(question)
    twice = stage_hints(question, [*hints, *hints])
    assert twice == stage_hints(question, hints)


def test_hints_are_in_question_order() -> None:
    hints = stage_hints("latest 2 orders, top 3 orders", read_hints("x"))
    assert hints == {}
    question = "top 3 orders and latest 2 orders"
    order = stage_hints(question, read_hints(question))["order_limit"]
    assert [hint.matched_text for hint in order] == [("top 3",), ("latest 2",)]


def test_each_value_is_its_own_where_step() -> None:
    question = "orders with total amount more than 5 and status pending"
    assert steps_of(question) == [[5], ["pending"]]


def test_a_between_range_is_one_where_step() -> None:
    assert steps_of("orders with total amount between 5 and 10") == [[5, 10]]


def test_a_number_of_days_belongs_to_the_previous_row_window() -> None:
    question = "orders more than 30 days since previous order per customer"
    assert steps_of(question) == []
    assert steps_of("orders with total amount more than 30 days") == [[30]]


def test_running_total_numbers_still_reach_where() -> None:
    question = "running total of total amount per customer is more than 10"
    assert steps_of(question) == [[10]]
    hints = read_hints(question)
    assert not asks_for_previous_row(stage_hints(question, hints)["window"])


def test_value_words_put_the_comparison_first() -> None:
    question = "orders with total amount more than 5 and status pending"
    first, second = extract_values(question, GRAPH)
    assert [words.text for words in value_words(first)] == ["more than", "5"]
    assert [words.text for words in value_words(second)] == ["pending"]


def test_only_numbers_may_filter_a_window() -> None:
    question = "orders with total amount more than 5 and status pending"
    numbers = window_values(extract_values(question, GRAPH))
    assert [value.kind for value in numbers] == [ValueKind.NUMBER]
