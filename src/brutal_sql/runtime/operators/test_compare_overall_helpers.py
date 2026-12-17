"""Tests for the compare-overall operator's helpers (ANT-100)."""

import pytest

from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.compare_columns import (
    choose_measure,
    fallback_fits,
    named_nearer,
    other_measure_names,
)
from brutal_sql.runtime.operators.compare_overall import (
    CompareOverall,
    can_compare,
    compare_phrase,
    is_plain_measure,
    read_compare_request,
)
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_compare_overall import (
    ORDERS,
    TWO_MEASURES,
    compare_parameters,
    make_hint,
)
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    shop_graph,
)

GRAPH = shop_graph()


def items_of(candidate: object) -> dict:
    """Return the candidate's output items by name."""
    return {item.name: item for item in output_items(GRAPH, candidate)}


def test_is_plain_measure() -> None:
    assert is_plain_measure(items_of(ORDERS)["orders.total_amount"])
    assert not is_plain_measure(items_of(ORDERS)["orders.ordered_at"])
    assert not is_plain_measure(items_of(COUNT_BY_CUSTOMER)["count_orders"])
    assert not is_plain_measure(items_of(AGG_BY_STATUS)["agg1"])


def test_can_compare() -> None:
    assert can_compare(ORDERS)
    assert not can_compare(COUNT_BY_CUSTOMER)
    assert not can_compare(AGG_BY_STATUS)


def test_read_compare_request_checks_the_allowlist() -> None:
    request = read_compare_request(compare_parameters("orders below average"))
    assert (request.comparison, request.function) == ("<", "AVG")
    assert read_compare_request({}) is None
    assert read_compare_request({"hint": make_hint(comparison=">=")}) is None
    with pytest.raises(OperatorError, match="compare_overall"):
        read_compare_request({"hint": "above average"})


def test_choose_measure_named_or_only() -> None:
    discount = read_compare_request(compare_parameters("discount above average"))
    measures = [i for i in items_of(TWO_MEASURES).values() if is_plain_measure(i)]
    assert choose_measure(GRAPH, measures, discount).name == "orders.discount"
    unnamed = read_compare_request(compare_parameters("orders above average amount"))
    assert choose_measure(GRAPH, measures, unnamed) is None
    assert choose_measure(GRAPH, measures[:1], unnamed) == measures[0]
    table_only = read_compare_request(compare_parameters("orders above average"))
    assert choose_measure(GRAPH, measures[:1], table_only) is None
    assert choose_measure(GRAPH, [], unnamed) is None


def test_named_nearer_and_other_measure_names() -> None:
    total = [items_of(ORDERS)["orders.total_amount"]]
    request = read_compare_request(compare_parameters("discount above average"))
    question, words = request.question, request.hint.words
    assert other_measure_names(GRAPH, {total[0].column}, {"total amount"}) == [
        ("discount",)
    ]
    assert named_nearer(GRAPH, total, words, question, 10**9)
    assert not named_nearer(GRAPH, total, words, "orders above average", 10**9)


@pytest.mark.parametrize(
    ("comparison", "function", "phrase"),
    [
        (">", "AVG", "with total amount above average"),
        ("<", "AVG", "with total amount below average"),
        ("=", "MAX", "with the highest total amount"),
        ("=", "MIN", "with the lowest total amount"),
    ],
)
def test_compare_phrase(comparison: str, function: str, phrase: str) -> None:
    item = items_of(ORDERS)["orders.total_amount"]
    assert compare_phrase(CompareOverall(item, comparison, function)) == phrase


def test_fallback_fits_needs_the_table_or_a_word_of_the_measure() -> None:
    total = items_of(ORDERS)["orders.total_amount"]
    for question in ("orders above the average amount", "above average total"):
        request = read_compare_request(compare_parameters(question))
        assert fallback_fits(GRAPH, total, request), question


@pytest.mark.parametrize(
    "question",
    [
        "customers above average",
        "orders above average",
        "above average number of orders",
    ],
)
def test_fallback_does_not_fit_unrelated_or_count_questions(question: str) -> None:
    total = items_of(ORDERS)["orders.total_amount"]
    request = read_compare_request(compare_parameters(question))
    assert not fallback_fits(GRAPH, total, request)


def test_fallback_never_fits_the_highest() -> None:
    total = items_of(ORDERS)["orders.total_amount"]
    hint = make_hint(function="MAX")
    request = read_compare_request({"hint": hint, "question": "orders amount"})
    assert not fallback_fits(GRAPH, total, request)
