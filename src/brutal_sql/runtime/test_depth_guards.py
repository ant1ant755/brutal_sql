"""Tests for the guards on deeper per-group candidates (ANT-128)."""

import pytest

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.depth_guards import (
    is_plain_question,
    keeps_ranked_rows,
    names_every_table,
    ranked_table,
)
from brutal_sql.runtime.operators import TopNPerGroupOperator, WindowOperator
from brutal_sql.runtime.pipeline_hints import stage_hints
from brutal_sql.runtime.test_pipeline_depth import (
    CUSTOMER_ORDER_ITEMS,
    CUSTOMER_ORDERS,
    CUSTOMERS,
    GRAPH,
    ITEMS,
    LATEST_2,
    LEFT_MANY,
    ORDERS,
)

TOP_N = TopNPerGroupOperator(GRAPH)


def plain_question(question: str) -> bool:
    """Return is_plain_question for question on GRAPH, with its hints."""
    hints = read_hints(question)
    every_hint = tuple(
        hint for found in stage_hints(question, hints).values() for hint in found
    )
    values = tuple(extract_values(question, GRAPH, hints))
    return is_plain_question(question, every_hint, values, GRAPH)


def top_n_parameters(question: str = LATEST_2) -> dict:
    """Return the top-N per group parameters of question."""
    (hint,) = [
        hint for hint in read_hints(question) if hint.operator == "top_n_per_group"
    ]
    return {"hint": hint, "question": question}


@pytest.mark.parametrize(
    "question",
    [
        LATEST_2,
        "most recent order per customer",
        "the 2 most recent orders per customer",
        "latest 2 orders for every customer",
        "running total of quantity per customer",
        "the customer's previous order",
    ],
)
def test_a_question_of_hint_table_column_and_function_words_is_plain(
    question: str,
) -> None:
    assert plain_question(question)


@pytest.mark.parametrize(
    "question",
    [
        "latest order per customer from the UK",
        "latest order per customer named Alice",
        "latest order per customer in Germany",
        "first 2 orders per customer that contain order items",
        "latest 2 orders per customer placed in 2026",
        "latest 2 orders per customer with total amount more than 5",
        "latest 2 orders per customer above $5",
    ],
)
def test_a_value_a_name_a_place_or_an_unread_word_is_not_plain(question: str) -> None:
    assert not plain_question(question)


def test_every_table_word_must_name_a_table_of_the_candidate() -> None:
    assert names_every_table(LATEST_2, CUSTOMER_ORDERS, GRAPH)
    assert not names_every_table(LATEST_2, ORDERS, GRAPH)
    items_question = "running total of quantity per customer of order items"
    assert names_every_table(items_question, ITEMS, GRAPH)
    assert not names_every_table(items_question, CUSTOMER_ORDERS, GRAPH)
    assert names_every_table("latest 2 per group", CUSTOMERS, GRAPH)


def test_the_ranked_table_is_read_from_the_window_call() -> None:
    by_order = 'ROW_NUMBER() OVER (PARTITION BY "o"."c" ORDER BY "orders"."at" DESC)'
    assert ranked_table(f"SELECT {by_order} AS rn") == "orders"
    summed = 'SUM("order_items"."quantity") OVER (ORDER BY "orders"."at")'
    assert ranked_table(f"SELECT {summed}") == "order_items"
    average = 'AVG("orders"."total_amount") OVER (PARTITION BY "orders"."c")'
    assert ranked_table(f"SELECT {average}") == "orders"


@pytest.mark.parametrize(
    "sql", ["SELECT 1", "SELECT ROW_NUMBER() OVER (PARTITION BY x) AS rn"]
)
def test_no_window_call_or_no_column_gives_no_ranked_table(sql: str) -> None:
    assert ranked_table(sql) is None


def test_a_candidate_holding_the_ranked_tables_rows_is_kept() -> None:
    assert keeps_ranked_rows(GRAPH, TOP_N, CUSTOMER_ORDERS, top_n_parameters())
    window = WindowOperator(GRAPH)
    question = "running total of quantity per customer"
    (hint,) = stage_hints(question, read_hints(question))["window"]
    parameters = {"hint": hint, "question": question}
    assert keeps_ranked_rows(GRAPH, window, ITEMS, parameters)


def test_a_three_table_tree_that_repeats_the_ranked_rows_is_refused() -> None:
    """customer JOIN orders JOIN order_items: one row per item, so a top-N
    over orders would rank an order once per item."""
    parameters = top_n_parameters()
    assert TOP_N.applies_to(CUSTOMER_ORDER_ITEMS, parameters)
    assert not keeps_ranked_rows(GRAPH, TOP_N, CUSTOMER_ORDER_ITEMS, parameters)


def test_a_left_join_that_adds_rows_is_refused() -> None:
    """customer LEFT JOIN orders: a customer with no order adds a NULL row,
    though top-N per group accepts it."""
    parameters = top_n_parameters()
    assert TOP_N.applies_to(LEFT_MANY, parameters)
    assert not keeps_ranked_rows(GRAPH, TOP_N, LEFT_MANY, parameters)
