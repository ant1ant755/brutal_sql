"""Tests for the AGG fill helpers and mention_spans (ANT-97)."""

from types import MappingProxyType

import pytest

from brutal_sql.runtime import Hint, MatchedWords, OperatorError, read_hints
from brutal_sql.runtime.operators import (
    SlotChoice,
    SlotOption,
    agg_slot_columns,
    choose_functions,
    mention_spans,
)
from brutal_sql.runtime.operators.agg_fill import (
    expand_versions,
    make_version,
    ranks_rows,
    read_functions,
    read_question_and_hints,
)
from brutal_sql.runtime.operators.test_agg_fill import (
    AMOUNT_BY_COUNTRY,
    items_candidate,
    shop_graph,
)


def test_mention_spans_finds_whole_word_mentions() -> None:
    question = "total amount and Total_Amount but not total amounts"
    assert mention_spans(question, ["total amount"]) == [(0, 12), (17, 29)]


def test_mention_spans_finds_nothing_for_an_unnamed_column() -> None:
    assert mention_spans("orders by country", ["total amount"]) == []


def test_make_version_tags_functions_in_slot_number_order() -> None:
    version = make_version({"agg10": "MIN", "agg2": "AVG"})
    assert version.variant == "avg_min"
    with pytest.raises(TypeError):
        version.functions["agg2"] = "SUM"


def test_expand_versions_multiplies_the_choices() -> None:
    first = SlotChoice("agg1", (SlotOption("SUM"), SlotOption("AVG")))
    choices = [first, SlotChoice("agg2", (SlotOption("MAX"),))]
    variants = [version.variant for version in expand_versions(choices)]
    assert variants == ["sum_max", "avg_max"]
    assert expand_versions([SlotChoice("agg1", ())]) == ()


def test_ranks_rows_is_false_only_for_a_single_total_row() -> None:
    assert ranks_rows(AMOUNT_BY_COUNTRY) is True
    assert ranks_rows(items_candidate("price", grouped=False)) is False


def test_read_functions_returns_the_checked_mapping() -> None:
    slots = agg_slot_columns(shop_graph(), AMOUNT_BY_COUNTRY)
    assert read_functions({}, slots) is None
    assert read_functions({"functions": {"agg1": "AVG"}}, slots) == {"agg1": "AVG"}
    with pytest.raises(OperatorError, match="SUM, AVG, MIN or MAX"):
        read_functions({"functions": {"agg1": "MEDIAN"}}, slots)


def test_read_question_and_hints_defaults_to_the_question_hints() -> None:
    question, hints = read_question_and_hints({"question": "average price"})
    assert question == "average price"
    assert hints == tuple(read_hints("average price"))
    assert read_question_and_hints({}) == (None, ())
    with pytest.raises(OperatorError, match="'hints' must be a sequence"):
        read_question_and_hints({"hints": 5})


def test_choose_functions_raises_for_a_hint_outside_the_allowlist() -> None:
    slots = agg_slot_columns(shop_graph(), AMOUNT_BY_COUNTRY)
    words = (MatchedWords("median", 0, 6),)
    hint = Hint("agg_fill", MappingProxyType({"function": "MEDIAN"}), words, "x")
    with pytest.raises(OperatorError, match="SUM, AVG, MIN or MAX"):
        choose_functions(slots, "median total amount", [hint], True)
