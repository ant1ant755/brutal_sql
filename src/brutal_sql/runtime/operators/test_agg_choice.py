"""Tests for choosing each AGG slot's function from hints (ANT-97)."""

from types import MappingProxyType

import pytest

from brutal_sql.runtime import Hint, MatchedWords, OperatorError, read_hints
from brutal_sql.runtime.operators import (
    agg_hint_words,
    agg_slot_columns,
    choose_functions,
)
from brutal_sql.runtime.operators.test_agg_fill import items_candidate, shop_graph

PRICE_AND_QUANTITY = agg_slot_columns(
    shop_graph(), items_candidate("price", "quantity")
)


def choose(question: str, ranks_rows: bool = True) -> list[tuple[str, ...]]:
    """Return the functions chosen for price and quantity."""
    hints = read_hints(question)
    choices = choose_functions(PRICE_AND_QUANTITY, question, hints, ranks_rows)
    return [choice.functions for choice in choices]


def bad_hint(function: object) -> Hint:
    """Return an agg_fill hint with the given function."""
    words = (MatchedWords("x", 0, 1),)
    parameters = MappingProxyType({"function": function})
    return Hint("agg_fill", parameters, words, "test")


def test_hint_words_pair_a_superlative_with_its_ordering() -> None:
    words = agg_hint_words(read_hints("who spent the most"))
    assert [(word.function, word.words.text) for word in words] == [
        ("SUM", "spent"),
        ("MAX", "the most"),
    ]
    assert words[0].order_hint is None
    assert words[1].order_hint.operator == "order_limit"


def test_each_named_slot_takes_its_nearest_hint() -> None:
    assert choose("average price and total quantity") == [("AVG",), ("SUM",)]
    assert choose("lowest quantity and highest price") == [("MAX",), ("MIN",)]


def test_a_named_slot_with_no_hint_is_expanded() -> None:
    assert choose("price and quantity") == [("SUM", "AVG", "MIN", "MAX")] * 2


def test_an_unnamed_slot_takes_the_free_hint() -> None:
    assert choose("average price and its total") == [("AVG",), ("SUM",)]


def test_an_unnamed_slot_with_two_free_functions_is_expanded() -> None:
    choices = choose("the lowest and the average, per category")
    assert choices == [("SUM", "AVG", "MIN", "MAX")] * 2


def test_superlative_ranks_rows_only_when_rows_are_entities() -> None:
    assert choose("which category sold the most") == [("SUM",), ("SUM",)]
    assert choose("which category sold the most", ranks_rows=False) == [
        ("MAX",),
        ("MAX",),
    ]


def test_choice_without_a_question_uses_free_hints() -> None:
    hints = read_hints("average")
    choices = choose_functions(PRICE_AND_QUANTITY, None, hints, True)
    assert [choice.functions for choice in choices] == [("AVG",), ("AVG",)]


@pytest.mark.parametrize("function", ["COUNT", "SUM(1); DROP TABLE x", None, 3])
def test_a_hint_with_a_function_outside_the_allowlist_raises(function: object) -> None:
    with pytest.raises(OperatorError, match="SUM, AVG, MIN or MAX"):
        agg_hint_words([bad_hint(function)])
