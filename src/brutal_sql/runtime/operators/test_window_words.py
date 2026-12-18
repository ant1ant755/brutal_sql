"""Tests for the window operator's question-word helpers (ANT-103)."""

import pytest

from brutal_sql.graph import ColumnRole, TableColumn
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators import is_window_filter, possessive_window_hint
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.test_window import make_hint, shop_graph
from brutal_sql.runtime.operators.window_words import (
    blank_words,
    kind_words,
    measure_by_one_word,
    names_a_measure,
    one_word_measures,
    speaks_of_time,
    table_named_after,
    table_names,
)
from brutal_sql.sentences.errors import SkeletonSentenceError

GRAPH = shop_graph()
AMOUNT = OutputItem(
    "orders.total_amount",
    '"orders"."total_amount"',
    TableColumn("orders", "total_amount"),
    ColumnRole.MEASURE,
    "total amount",
)
ORDERED_AT = OutputItem(
    "orders.ordered_at",
    '"orders"."ordered_at"',
    TableColumn("orders", "ordered_at"),
    ColumnRole.DATE,
    "ordered at",
)


def window_hint(question: str) -> Hint:
    """Return the question's window hint."""
    return next(h for h in read_hints(question) if h.operator == "window")


def test_kind_words_and_blanking_keep_positions() -> None:
    question = "orders with running total of quantity per customer"
    hint = window_hint(question)
    assert kind_words(hint).text == "running total"
    blanked = blank_words(question, hint.words)
    assert len(blanked) == len(question)
    assert "running" not in blanked and "customer" not in blanked
    assert kind_words(make_hint("per customer")) is None


def test_speaks_of_time_outside_the_hint_words() -> None:
    question = "orders with time since previous order"
    assert speaks_of_time(question, window_hint(question))
    other = "orders with change in total amount since previous order"
    assert not speaks_of_time(other, window_hint(other))


def test_table_named_after_prefers_the_longest_name() -> None:
    assert table_named_after(GRAPH, "previous order items", 8) == "order_items"
    assert table_named_after(GRAPH, "previous orders", 8) == "orders"
    assert table_named_after(GRAPH, "previous  complaint", 8) == "complaints"
    assert table_named_after(GRAPH, "previous ordering", 8) is None
    assert table_named_after(GRAPH, "running total of x", 13) is None
    assert table_names("order_items") == ("order items", "order item")


def test_a_measure_is_named_by_a_word_only_it_has() -> None:
    assert one_word_measures(GRAPH, "order amount") == {
        TableColumn("orders", "total_amount")
    }
    assert measure_by_one_word(GRAPH, [AMOUNT], "the order amount") == AMOUNT
    assert measure_by_one_word(GRAPH, [AMOUNT], "amount and quantity") is None
    assert measure_by_one_word(GRAPH, [AMOUNT], "the quantity") is None
    assert measure_by_one_word(GRAPH, [AMOUNT], "nothing here") is None


def test_names_a_measure_in_full_or_by_one_word() -> None:
    assert names_a_measure(GRAPH, "with total amount")
    assert names_a_measure(GRAPH, "with quantity")
    assert not names_a_measure(GRAPH, "time since previous order")


def test_a_number_before_days_is_never_a_filter() -> None:
    question = "orders more than 30 days since previous order"
    value = extract_values(question, GRAPH)[0]
    hint = window_hint(question)
    assert not is_window_filter(GRAPH, question, value, hint, ORDERED_AT)
    assert not is_window_filter(GRAPH, question, value, hint, AMOUNT)


def test_a_number_after_the_window_words_filters_a_running_total() -> None:
    question = "running total of total amount per customer more than 9"
    value = extract_values(question, GRAPH)[0]
    hint = window_hint(question)
    assert is_window_filter(GRAPH, question, value, hint, AMOUNT)
    assert not is_window_filter(GRAPH, question, value, hint, ORDERED_AT)


def test_a_number_without_a_comparison_is_not_a_filter() -> None:
    question = "running total of total amount per customer 9"
    value = extract_values(question, GRAPH)[0]
    assert not is_window_filter(GRAPH, question, value, window_hint(question), AMOUNT)


def test_possessive_previous_gives_a_partition() -> None:
    question = "days between each order and their customer’s last order"
    hint = possessive_window_hint(question)
    assert hint.operator == "window"
    assert dict(hint.parameters) == {"kind": "previous", "partition": "customer"}
    assert hint.words == (MatchedWords("their customer’s last", 28, 49),)
    assert possessive_window_hint("orders per customer") is None
    assert possessive_window_hint(42) is None


def test_blank_words_with_no_words_leaves_the_question_as_it_is() -> None:
    question = "orders with time since previous order"
    assert blank_words(question, []) == question
    assert blank_words("", []) == ""
    edge = MatchedWords("orders", 0, 6)
    assert blank_words(question, [edge, edge]) == " " * 6 + question[6:]


def test_table_names_gives_one_name_when_singular_is_the_same() -> None:
    assert table_names("orders") == ("orders", "order")
    assert table_names("staff") == ("staff",)
    assert table_names("Order_Items") == ("order items", "order item")


def test_table_names_refuses_a_name_with_no_readable_word() -> None:
    with pytest.raises(ValueError, match="no readable word"):
        table_names("_")
    for blank in ("", "   "):
        with pytest.raises(SkeletonSentenceError, match="non-blank"):
            table_names(blank)
