"""Tests for the guards on deeper per-group candidates (ANT-128)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.depth_guards import (
    asks_only_window_columns,
    fits_single_table,
    is_plain_question,
    ranked_noun,
    single_table,
    window_fits,
)
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators import TopNPerGroupOperator
from brutal_sql.runtime.pipeline_depth import grouping_hints
from brutal_sql.runtime.pipeline_hints import stage_hints
from brutal_sql.runtime.test_pipeline_depth import (
    COMPLAINTS,
    CUSTOMER_ORDER_ITEMS,
    CUSTOMER_ORDERS,
    FILTERED,
    GRAPH,
    GROUPED,
    ITEMS,
    LATEST_2,
    LEFT_MANY,
    ORDER_AMOUNTS,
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


def hint_of(question: str) -> Hint:
    """Return the question's first grouping hint."""
    found = grouping_hints(question, read_hints(question))
    return next(hint for hints in found.values() for hint in hints)


def test_a_from_line_alone_is_a_single_table() -> None:
    assert single_table(ORDERS.sql_template) == "orders"
    assert single_table(COMPLAINTS.sql_template) == "complaints"


@pytest.mark.parametrize(
    "candidate",
    [CUSTOMER_ORDERS, LEFT_MANY, CUSTOMER_ORDER_ITEMS, ITEMS, FILTERED, GROUPED],
)
def test_a_join_a_filter_or_a_grouping_is_no_single_table(
    candidate: Candidate,
) -> None:
    assert single_table(candidate.sql_template) is None


def test_a_renamed_table_is_no_single_table() -> None:
    assert single_table('SELECT "o"."id"\nFROM "shop"."orders" AS "o"') is None


@pytest.mark.parametrize(
    ("question", "table"),
    [
        (LATEST_2, "orders"),
        ("top 1 order by quantity per customer", "orders"),
        ("top 1 order item by quantity per customer", "order_items"),
        ("last 1 complaint per customer", "complaints"),
    ],
)
def test_the_ranked_noun_is_the_last_table_before_the_partition(
    question: str, table: str
) -> None:
    assert ranked_noun(question, hint_of(question), GRAPH) == table


def test_no_table_before_the_partition_gives_no_ranked_noun() -> None:
    question = "running total of total amount per customer"
    assert ranked_noun(question, hint_of(question), GRAPH) is None


def test_the_single_table_the_question_ranks_fits() -> None:
    assert fits_single_table(LATEST_2, hint_of(LATEST_2), ORDERS, GRAPH)
    question = "running total of total amount of orders per customer"
    assert fits_single_table(question, hint_of(question), ORDER_AMOUNTS, GRAPH)


@pytest.mark.parametrize(
    ("question", "candidate"),
    [
        (LATEST_2, CUSTOMER_ORDERS),
        (LATEST_2, COMPLAINTS),
        ("top 2 orders by quantity per customer", ORDERS),
        ("latest 2 orders per customer country", ORDERS),
        ("latest 2 orders per customer of order items", ORDERS),
    ],
)
def test_a_join_another_ranked_table_or_another_tables_word_does_not_fit(
    question: str, candidate: Candidate
) -> None:
    assert not fits_single_table(question, hint_of(question), candidate, GRAPH)


def test_a_window_in_the_table_by_a_not_null_key_fits() -> None:
    applied = TOP_N.apply(ORDERS, top_n_parameters()).sql_template
    assert window_fits(applied, "orders", "customer", GRAPH)


@pytest.mark.parametrize(
    ("sql", "table", "partition"),
    [
        (
            'ROW_NUMBER() OVER (PARTITION BY "orders"."customer_id" ORDER BY '
            '"order_items"."quantity" DESC)',
            "orders",
            "customer",
        ),
        (
            'ROW_NUMBER() OVER (PARTITION BY "complaints"."order_id" ORDER BY '
            '"complaints"."created_at" DESC)',
            "complaints",
            "order",
        ),
        (
            'ROW_NUMBER() OVER (PARTITION BY "orders"."id" ORDER BY '
            '"orders"."ordered_at" DESC)',
            "orders",
            "customer",
        ),
        ("SELECT 1", "orders", "customer"),
    ],
)
def test_another_tables_column_a_nullable_group_or_no_window_does_not_fit(
    sql: str, table: str, partition: str
) -> None:
    """quantity is an order_items column; complaints.order_id is nullable;
    orders.id is no key to customer."""
    assert not window_fits(f"SELECT {sql} AS rn", table, partition, GRAPH)


def latest_window_sql() -> str:
    """Return the top-N SQL of "latest 2 orders per customer" on ORDERS."""
    return TOP_N.apply(ORDERS, top_n_parameters()).sql_template


@pytest.mark.parametrize(
    "question",
    [
        LATEST_2,
        "latest 2 orders per customer id",
        "latest 2 orders by ordered at per customer",
        "latest 2 orders per customer ordered",
    ],
)
def test_a_question_naming_only_the_windows_columns_is_read(question: str) -> None:
    """ "id", "ordered" and "at" are words of the window's customer_id and
    ordered_at."""
    assert asks_only_window_columns(question, latest_window_sql(), "orders", GRAPH)


@pytest.mark.parametrize(
    "question",
    [
        "latest 1 order total amount per customer",
        "latest 2 orders amount per customer",
        "latest 2 orders total amount per customer",
        "latest 2 total orders per customer",
        "latest 2 orders total per customer",
        "latest 2 orders' total per customer",
        "latest 2 orders per customer total",
        "latest 2 orders by total per customer",
        "latest 2 orders amounts per customer",
        "latest 2 orders per customer country",
    ],
)
def test_a_column_the_window_never_reads_is_refused(question: str) -> None:
    """Any word of total_amount (or of customer.country) is a column a
    window over ordered_at neither ranks nor shows."""
    sql = latest_window_sql()
    assert not asks_only_window_columns(question, sql, "orders", GRAPH)


def test_no_window_call_reads_no_column() -> None:
    assert not asks_only_window_columns(LATEST_2, "SELECT 1", "orders", GRAPH)
