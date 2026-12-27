"""Tests for the subject of a "their" day gap (ANT-133), on the hand-built
shop graph of test_window.py."""

import pytest

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operator import OperatorError, Rewrite
from brutal_sql.runtime.operators.test_window import (
    FROM,
    JOIN_CUSTOMER,
    OPERATOR,
    ORDERS,
    plain,
    shop_graph,
)
from brutal_sql.runtime.operators.window_columns import WindowRequest
from brutal_sql.runtime.operators.window_day_gap import DAY_GAP
from brutal_sql.runtime.operators.window_subject import (
    SUBJECT_RULE,
    all_names,
    clause_names_rows,
    distinct_sql,
    distinct_subject,
    has_key_to,
    is_row_verb,
    shows_key,
    shows_table,
    subject_sentence,
    subject_window_hint,
    table_named,
)

GRAPH = shop_graph()
ORDERS_OF_CUSTOMERS = plain(
    ("customer.id", "customer.country", "orders.id", "orders.customer_id")
    + ("orders.ordered_at",),
    FROM["orders"],
    JOIN_CUSTOMER,
)
ORDERED = "customers who ordered more than 30 days after their previous order"


def subject_parameters(question: str, with_number: bool = True) -> dict:
    """Return the subject hint of question, the question and its number."""
    hint = subject_window_hint(question)
    assert hint is not None
    parameters: dict = {"hint": hint, "question": question}
    if with_number:
        parameters[DAY_GAP] = extract_values(question, GRAPH)[0]
    return parameters


def test_the_hint_reads_the_subject_clause_and_previous() -> None:
    hint = subject_window_hint(ORDERED)
    assert hint.rule == SUBJECT_RULE and hint.operator == "window"
    assert dict(hint.parameters) == {"kind": "previous", "partition": "customer"}
    assert hint.matched_text == ("customers", "who ordered", "previous")
    assert all(ORDERED[w.start : w.end] == w.text for w in hint.words)


@pytest.mark.parametrize(
    "question",
    [
        "customers who ordered more than 30 days after the previous order",
        "orders placed more than 30 days after their previous order",
        "customers who ordered with time since their previous order",
        "customers who ordered more than thirty days after their previous order",
        "customers who ordered more than 30 days before their previous order",
        "customers ordered more than 30 days after their previous order",
        None,
        42,
    ],
)
def test_no_hint_outside_the_shape(question: object) -> None:
    assert subject_window_hint(question) is None


@pytest.mark.parametrize(
    ("question", "number"),
    [
        (ORDERED, 30),
        ("customers who placed an order at least 3 days after their previous order", 3),
        (
            "show all customers that placed orders less than 9 days since their "
            "previous order",
            9,
        ),
        ("customer who made an order at most 2 days after their previous orders", 2),
    ],
)
def test_the_subject_partitions_the_day_gap(question: str, number: int) -> None:
    windowed, values = OPERATOR.apply_with_values(
        ORDERS_OF_CUSTOMERS, subject_parameters(question)
    )
    assert 'PARTITION BY "orders"."customer_id"' in windowed.sql_template
    assert windowed.sql_template.endswith(
        'WHERE "windowed"."days_since_previous" {op1} {value1}'
    )
    assert values == {"value1": number}
    assert windowed.sentence.endswith(f"{number} days after their previous order.")


@pytest.mark.parametrize(
    "question",
    [
        "customers from UK who ordered more than 30 days after their previous order",
        "UK customers who ordered more than 30 days after their previous order",
        "customers who reviewed more than 30 days after their previous order",
        "customers who ordered more than 30 days after their previous complaint",
        "visitors who ordered more than 30 days after their previous order",
        "orders who ordered more than 30 days after their previous order",
        "customers who placed a complaint more than 3 days after their previous "
        "order",
        "customers who ordered more than 2 days after their previous order with "
        "total amount",
    ],
)
def test_a_subject_that_does_not_fit_refuses(question: str) -> None:
    assert not OPERATOR.applies_to(ORDERS_OF_CUSTOMERS, subject_parameters(question))


def test_a_candidate_that_shows_no_subject_column_refuses() -> None:
    assert not OPERATOR.applies_to(ORDERS, subject_parameters(ORDERED))


def test_the_subject_hint_needs_its_day_gap() -> None:
    parameters = subject_parameters(ORDERED, with_number=False)
    assert not OPERATOR.applies_to(ORDERS_OF_CUSTOMERS, parameters)


def test_row_verbs_and_placing_clauses() -> None:
    assert is_row_verb("ordered", "orders")
    assert is_row_verb("complained", "complaints")
    assert not is_row_verb("order", "orders")
    assert not is_row_verb("reviewed", "orders")
    assert not is_row_verb("used", "orders")
    assert clause_names_rows(["placed", "an", "order"], "orders")
    assert clause_names_rows(["filed", "complaints"], "complaints")
    assert not clause_names_rows(["placed", "a", "complaint"], "orders")
    assert not clause_names_rows(["wanted", "an", "order"], "orders")
    assert not clause_names_rows([], "orders")


def test_the_subject_table_and_its_key() -> None:
    assert table_named(GRAPH, "Customers") == "customer"
    assert table_named(GRAPH, "customer") == "customer"
    assert table_named(GRAPH, "visitors") is None
    assert has_key_to(GRAPH, "orders", "customer")
    assert not has_key_to(GRAPH, "customer", "orders")
    assert not has_key_to(GRAPH, "orders", "orders")
    assert not has_key_to(GRAPH, "nowhere", "customer")


def test_the_answer_lists_each_subject_row_once() -> None:
    windowed = OPERATOR.apply(ORDERS_OF_CUSTOMERS, subject_parameters(ORDERED))
    lines = windowed.sql_template.split("\n")
    assert lines[0] == (
        'SELECT DISTINCT "windowed"."customer.id", "windowed"."customer.country" '
        "FROM ("
    )
    assert lines[-2] == (
        ') AS "windowed" ("customer.id", "customer.country", "orders.id", '
        '"orders.customer_id", "orders.ordered_at", "days_since_previous")'
    )
    assert windowed.output_columns == ("customer.id", "customer.country")


def test_a_plain_day_gap_keeps_every_row() -> None:
    question = "orders more than 30 days after their previous order per customer"
    hint = next(h for h in read_hints(question) if h.operator == "window")
    parameters = {"hint": hint, "question": question}
    parameters[DAY_GAP] = extract_values(question, GRAPH)[0]
    windowed = OPERATOR.apply(ORDERS_OF_CUSTOMERS, parameters)
    assert windowed.sql_template.startswith("SELECT * FROM (")


def test_shows_table_reads_plain_output_columns() -> None:
    assert shows_table(GRAPH, ORDERS_OF_CUSTOMERS, "customer")
    assert shows_table(GRAPH, ORDERS, "orders")
    assert not shows_table(GRAPH, ORDERS, "customer")
    assert not shows_table(GRAPH, ORDERS_OF_CUSTOMERS, "complaints")


def test_all_names_are_singular_and_plural() -> None:
    assert all_names("order_items") == {"order items", "order item"}
    assert all_names("customer") == {"customer", "customers"}
    assert "orders" in all_names("orders") and "order" in all_names("orders")
    assert "customer" not in all_names("orders")


def test_the_sentence_says_one_row_per_subject() -> None:
    windowed = OPERATOR.apply(ORDERS_OF_CUSTOMERS, subject_parameters(ORDERED))
    assert windowed.sentence == (
        "each customer with an order more than 30 days after their previous order."
    )
    assert subject_sentence("customer", "complaints", ">=", 1) == (
        "each customer with a complaint at least 1 day after their previous "
        "complaint."
    )
    with pytest.raises(OperatorError, match="comparison"):
        subject_sentence("customer", "orders", "=", 30)


def test_distinct_sql_needs_a_wrapped_window() -> None:
    wrapped = 'SELECT * FROM (\nSELECT "a"."id"\n) AS "windowed"\nWHERE x'
    assert distinct_sql(wrapped, ("a.id",), ("a.id",)) == (
        'SELECT DISTINCT "windowed"."a.id" FROM (\nSELECT "a"."id"\n'
        ') AS "windowed" ("a.id")\nWHERE x'
    )
    for sql in ('SELECT "a"."id"', 'SELECT * FROM (\nSELECT "a"."id"\n) AS "w"'):
        with pytest.raises(OperatorError, match="wrapped window"):
            distinct_sql(sql, ("a.id",), ("a.id",))


def test_distinct_subject_needs_a_subject_column_and_a_day_gap() -> None:
    parameters = subject_parameters(ORDERED)
    request = WindowRequest(
        parameters["hint"], "previous", "customer", ORDERED, None, parameters[DAY_GAP]
    )
    found = Rewrite('SELECT * FROM (\nx\n) AS "windowed"', (), (), "", ("a",))
    with pytest.raises(OperatorError, match="subject table"):
        distinct_subject(GRAPH, ORDERS, request, found)
    no_gap = WindowRequest(parameters["hint"], "previous", "customer", ORDERED)
    with pytest.raises(OperatorError, match="subject table"):
        distinct_subject(GRAPH, ORDERS_OF_CUSTOMERS, no_gap, found)


def test_the_subject_key_must_be_shown() -> None:
    no_key = plain(
        ("customer.country", "orders.id", "orders.customer_id", "orders.ordered_at"),
        FROM["orders"],
        JOIN_CUSTOMER,
    )
    assert shows_key(GRAPH, ORDERS_OF_CUSTOMERS, "customer")
    assert not shows_key(GRAPH, no_key, "customer")
    assert not shows_key(GRAPH, ORDERS, "customer")
    assert not OPERATOR.applies_to(no_key, subject_parameters(ORDERED))
