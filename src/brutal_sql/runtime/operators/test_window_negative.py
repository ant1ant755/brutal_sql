"""Where the window operator (ANT-103) does not apply, and what it raises."""

import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import WindowOperator, possessive_window_hint
from brutal_sql.runtime.operators.test_where import COUNT_BY_CUSTOMER, SEMI_ORDERS
from brutal_sql.runtime.operators.test_window import (
    FROM,
    JOIN_ORDERS,
    OPERATOR,
    ORDERS,
    PER_CUSTOMER,
    make_hint,
    plain,
    window_parameters,
)

RUNNING = "orders with running total of total amount per customer"
VISITS = 'FROM "shop"."visits" AS "visits"'
NO_DATE = plain(
    ("orders.id", "orders.customer_id", "orders.total_amount"), FROM["orders"]
)


def refuses(candidate: Candidate, question: str, with_value: bool = False) -> bool:
    """Return True if the operator does not apply to the question's window."""
    parameters = window_parameters(question, with_value)
    return not OPERATOR.applies_to(candidate, parameters)


def test_without_a_date_column_in_the_output_it_does_not_apply() -> None:
    assert refuses(NO_DATE, PER_CUSTOMER)
    assert refuses(NO_DATE, RUNNING)
    with pytest.raises(OperatorError, match="does not apply"):
        OPERATOR.rewrite(NO_DATE, window_parameters(RUNNING))


def test_an_aggregation_or_a_filtered_candidate_is_refused() -> None:
    assert refuses(COUNT_BY_CUSTOMER, PER_CUSTOMER)
    assert refuses(SEMI_ORDERS, PER_CUSTOMER)
    where = dataclasses.replace(
        ORDERS, sql_template=ORDERS.sql_template + '\nWHERE "orders"."id" > 1'
    )
    assert refuses(where, PER_CUSTOMER)


def test_ordered_or_already_windowed_sql_is_refused() -> None:
    ordered = dataclasses.replace(
        ORDERS, sql_template=ORDERS.sql_template + '\nORDER BY "orders"."id"'
    )
    assert refuses(ordered, PER_CUSTOMER)
    windowed = OPERATOR.apply(ORDERS, window_parameters(RUNNING))
    assert refuses(windowed, PER_CUSTOMER)


def test_rows_repeated_by_a_join_are_refused() -> None:
    fanned = plain(
        ("orders.id", "orders.customer_id", "orders.ordered_at", "order_items.id"),
        FROM["order_items"],
        JOIN_ORDERS.format("order_items"),
    )
    assert refuses(fanned, PER_CUSTOMER)


def test_a_previous_table_other_than_the_row_table_is_refused() -> None:
    assert refuses(ORDERS, "orders with time since previous complaint per customer")
    question = "orders with change in total amount since previous complaint"
    assert refuses(ORDERS, question)


def test_partitions_that_do_not_fit_are_refused() -> None:
    assert refuses(ORDERS, "orders with time since previous order per order")
    assert refuses(ORDERS, "orders with time since previous order per country")
    assert refuses(ORDERS, "orders with running total of total amount per total")


def test_a_measure_the_question_does_not_name_is_never_guessed() -> None:
    assert refuses(ORDERS, "orders with running total per customer")
    question = "orders with change in quantity since previous order"
    assert refuses(ORDERS, question)


def test_two_dates_nobody_names_are_refused() -> None:
    graph = Graph(
        "shop",
        [
            EntityNode(
                "visits",
                [
                    EntityAttribute("id", "id", ColumnRole.KEY),
                    EntityAttribute("seen_at", "seen_at", ColumnRole.DATE),
                    EntityAttribute("left_at", "left_at", ColumnRole.DATE),
                ],
                primary_key=("id",),
            )
        ],
    )
    visits = plain(("visits.id", "visits.seen_at", "visits.left_at"), VISITS)
    parameters = {"hint": make_hint(kind="previous"), "question": "previous visit"}
    assert not WindowOperator(graph).applies_to(visits, parameters)
    named = {"hint": make_hint(kind="previous"), "question": "previous visit seen at"}
    assert WindowOperator(graph).applies_to(visits, named)


def test_a_date_on_the_nullable_side_of_a_left_join_is_not_used() -> None:
    complaints = plain(
        ("complaints.id", "orders.ordered_at", "orders.total_amount"),
        FROM["complaints"],
        "LEFT " + JOIN_ORDERS.format("complaints"),
    )
    assert refuses(complaints, "complaints with time since previous complaint")


def test_an_existing_window_column_name_is_refused() -> None:
    named = dataclasses.replace(
        ORDERS,
        output_columns=ORDERS.output_columns[:3] + ("orders.running_total",),
    )
    assert refuses(named, "orders with running total of total amount")


def test_a_value_that_is_not_about_the_window_does_not_apply() -> None:
    assert refuses(ORDERS, "orders with more than 30 since previous order", True)
    question = "orders with total amount more than 9 and running total of total amount"
    assert refuses(ORDERS, question, True)
    later = "orders with running total of total amount and quantity more than 9"
    assert refuses(ORDERS, later, True)
    assert refuses(ORDERS, "running total of total amount is more than 9 days", True)


def test_bad_hint_parameters_and_question_only_do_not_apply() -> None:
    for hint in (
        make_hint(kind="next"),
        make_hint(kind=3),
        make_hint(kind="previous", partition=""),
        make_hint(kind="previous", partition=7),
    ):
        assert not OPERATOR.applies_to(ORDERS, {"hint": hint, "question": "x"})
    hint = make_hint(kind="previous")
    assert not OPERATOR.applies_to(ORDERS, {"hint": hint, "question": 5})
    assert not OPERATOR.applies_to(ORDERS, {"hint": hint})
    assert not OPERATOR.applies_to(ORDERS, {"question": PER_CUSTOMER})


def test_caller_mistakes_raise() -> None:
    other = Hint("where", MappingProxyType({}), (), "test")
    with pytest.raises(OperatorError, match="'hint' must be a 'window' Hint"):
        OPERATOR.applies_to(ORDERS, {"hint": other, "question": "x"})
    hint = make_hint(kind="previous")
    with pytest.raises(OperatorError, match="'value' must be a Value"):
        OPERATOR.applies_to(ORDERS, {"hint": hint, "question": "x", "value": 3})
    with pytest.raises(OperatorError):
        OPERATOR.applies_to("not a candidate", {"hint": hint})
    with pytest.raises(OperatorError):
        OPERATOR.applies_to(ORDERS, ["not", "a", "mapping"])
    with pytest.raises(OperatorError, match="graph must be a Graph"):
        WindowOperator("not a graph")


def test_a_row_table_without_a_primary_key_is_refused() -> None:
    graph = Graph(
        "shop",
        [
            EntityNode(
                "visits",
                [
                    EntityAttribute("id", "id", ColumnRole.KEY),
                    EntityAttribute("seen_at", "seen_at", ColumnRole.DATE),
                ],
            )
        ],
    )
    visits = plain(("visits.id", "visits.seen_at"), VISITS)
    parameters = {"hint": make_hint(kind="previous"), "question": "previous visit"}
    assert not WindowOperator(graph).applies_to(visits, parameters)


def test_the_customers_last_order_never_measures_complaints() -> None:
    complaints = plain(
        ("complaints.id", "complaints.order_id", "complaints.created_at"),
        FROM["complaints"],
    )
    question = "days between each complaint and the customer's last order"
    hint = possessive_window_hint(question)
    assert not OPERATOR.applies_to(complaints, {"hint": hint, "question": question})
    own = "days between each complaint and the order's last complaint"
    hint = possessive_window_hint(own)
    assert OPERATOR.applies_to(complaints, {"hint": hint, "question": own})
