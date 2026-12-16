"""Tests for choosing the column an ordering sorts by (ANT-98)."""

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators import choose_sort_item, is_date_wording
from brutal_sql.runtime.operators.order_columns import nearest_item, words_span
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    FULL_ORDERS,
    ORDERS_FROM,
    orders_candidate,
    shop_graph,
)


def sort_name(candidate: Candidate, question: str, **options: str) -> str | None:
    """Return the name of the column the question's ordering hint sorts by."""
    hint = next(h for h in read_hints(question) if h.operator == "order_limit")
    item = choose_sort_item(shop_graph(), candidate, hint.words, question, **options)
    return None if item is None else item.name


def test_date_wording_sorts_by_the_date_column() -> None:
    assert sort_name(FULL_ORDERS, "latest 2 orders") == "orders.ordered_at"
    assert sort_name(FULL_ORDERS, "earliest order") == "orders.ordered_at"


def test_count_candidate_sorts_by_its_count() -> None:
    question = "customer with the most orders"
    assert sort_name(COUNT_BY_CUSTOMER, question) == "count_orders"


def test_agg_candidate_sorts_by_its_aggregate() -> None:
    question = "status with the highest total amount"
    assert sort_name(AGG_BY_STATUS, question) == "agg1"


def test_plain_candidate_sorts_by_the_measure_named_nearest() -> None:
    assert sort_name(FULL_ORDERS, "top 3 orders by total amount") == (
        "orders.total_amount"
    )
    candidate = orders_candidate("id", "total_amount", "discount")
    assert sort_name(candidate, "top 3 by discount") == "orders.discount"


def test_explicit_sort_column_wins_when_it_is_an_output_column() -> None:
    question = "status with the most"
    assert sort_name(AGG_BY_STATUS, question, sort_column="agg1") == "agg1"
    assert sort_name(AGG_BY_STATUS, question, sort_column="agg2") is None


def test_no_column_without_a_date_or_a_named_measure() -> None:
    no_date = orders_candidate("id", "total_amount")
    assert sort_name(no_date, "latest 2 orders") is None
    assert sort_name(FULL_ORDERS, "top 3 orders") is None


def test_no_column_on_a_single_row_aggregation() -> None:
    total = Candidate(
        candidate_id="orders[]/g1/r:orders",
        sentence="orders, number of orders.",
        sql_template=f'SELECT COUNT(DISTINCT "orders"."id") AS "count_orders"\n'
        f"{ORDERS_FROM}",
        slots=(),
        tree_key="orders[]",
        shape_id="orders[]/g1",
        output_columns=("count_orders",),
    )
    assert sort_name(total, "the most orders") is None


def test_is_date_wording() -> None:
    assert is_date_wording([MatchedWords("most recent", 0, 11)]) is True
    assert is_date_wording([MatchedWords("First 3", 0, 7)]) is True
    assert is_date_wording([MatchedWords("the most", 0, 8)]) is False
    assert is_date_wording([MatchedWords("firstly", 0, 7)]) is False
    assert is_date_wording([]) is False


def test_nearest_item_and_words_span_edge_cases() -> None:
    items = output_items(shop_graph(), FULL_ORDERS)
    assert nearest_item([], [], "orders", named_only=False) is None
    assert nearest_item(items, [], None, named_only=False) == items[0]
    assert nearest_item(items, [], None, named_only=True) is None
    words = [MatchedWords("top 3", 4, 9), MatchedWords("per x", 20, 25)]
    assert words_span(words) == MatchedWords("top 3", 4, 25)
    assert words_span([]) == MatchedWords("", 0, 0)
