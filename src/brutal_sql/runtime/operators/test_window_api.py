"""Direct tests of read_window_request, choose_window and window_phrase
(ANT-103, review 1)."""

import dataclasses

import pytest

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    WindowRequest,
    choose_window,
    read_window_request,
    window_phrase,
)
from brutal_sql.runtime.operators.test_window import (
    FROM,
    ORDERS,
    PER_CUSTOMER,
    make_hint,
    shop_graph,
)

GRAPH = shop_graph()


def request(question: str) -> WindowRequest:
    """Return the checked request of the question's window hint."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    return read_window_request({"hint": hint, "question": question})


def test_read_window_request_checks_and_keeps_the_hint() -> None:
    checked = request(PER_CUSTOMER)
    assert (checked.kind, checked.partition) == ("previous", "customer")
    assert checked.question == PER_CUSTOMER and checked.value is None
    question = "orders with more than 30 days since previous order"
    hint = next(h for h in read_hints(question) if h.operator == "window")
    value = extract_values(question, GRAPH)[0]
    parameters = {"hint": hint, "question": question, "value": value}
    assert read_window_request(parameters).value == value


@pytest.mark.parametrize(
    "parameters",
    [
        {},
        {"hint": make_hint(kind="previous")},
        {"hint": make_hint(kind="previous"), "question": None},
        {"hint": make_hint(kind="later"), "question": "previous"},
        {"hint": make_hint(kind="previous", partition=1), "question": "previous"},
        {"hint": make_hint(kind="previous"), "question": "an other question"},
        {"hint": make_hint(kind="previous"), "question": ""},
    ],
)
def test_read_window_request_gives_none_for_unusable_input(parameters: dict) -> None:
    assert read_window_request(parameters) is None


def test_read_window_request_raises_for_caller_mistakes() -> None:
    where = Hint("where", {}, (), "test")
    with pytest.raises(OperatorError, match="'hint' must be"):
        read_window_request({"hint": where, "question": "x"})
    with pytest.raises(OperatorError, match="'value' must be"):
        read_window_request({"hint": make_hint(kind="previous"), "value": 1})


def test_choose_window_picks_target_order_partition_and_keys() -> None:
    choice = choose_window(GRAPH, ORDERS, request(PER_CUSTOMER))
    assert choice.target.name == choice.order.name == "orders.ordered_at"
    assert choice.partition.item.name == "orders.customer_id"
    assert choice.row_table == "orders"
    assert choice.keys == ('"orders"."id"',)
    assert choice.spec.column == "days_since_previous"


def test_choose_window_gives_none_where_it_does_not_fit() -> None:
    ordered = dataclasses.replace(
        ORDERS, sql_template=ORDERS.sql_template + "\nORDER BY 1"
    )
    assert choose_window(GRAPH, ordered, request(PER_CUSTOMER)) is None
    no_date = dataclasses.replace(
        ORDERS,
        sql_template=f'SELECT "orders"."id"\n{FROM["orders"]}',
        output_columns=("orders.id",),
    )
    assert choose_window(GRAPH, no_date, request(PER_CUSTOMER)) is None
    unnamed = request("orders with running total per customer")
    assert choose_window(GRAPH, ORDERS, unnamed) is None


def test_window_phrase_names_each_kind_from_the_schema() -> None:
    running = request("orders with running total of total amount per customer")
    choice = choose_window(GRAPH, ORDERS, running)
    assert window_phrase(choice) == "with running total of total amount per customer"
    change = request("orders with change in total amount since previous order")
    choice = choose_window(GRAPH, ORDERS, change)
    assert window_phrase(choice) == "with change in total amount since previous order"


def test_window_phrase_adds_the_filter_of_a_running_total() -> None:
    question = "orders with running total of total amount per customer is more than 10"
    choice = choose_window(GRAPH, ORDERS, request(question))
    value = extract_values(question, GRAPH)[0]
    assert window_phrase(choice, value) == (
        "with running total of total amount per customer, greater than 10"
    )
    assert "10" not in window_phrase(choice)
