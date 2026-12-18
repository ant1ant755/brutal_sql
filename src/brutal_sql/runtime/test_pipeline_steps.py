"""Tests for the pipeline's records and step helpers (ANT-105)."""

from types import MappingProxyType

import pytest

from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.agg_fill import AggFillVersion
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    FULL_ORDERS,
    SEMI_ORDERS,
    shop_graph,
)
from brutal_sql.runtime.pipeline import STAGES, pipeline_registry
from brutal_sql.runtime.pipeline_hints import is_range_pair
from brutal_sql.runtime.pipeline_model import (
    Step,
    Version,
    add_not_applicable,
    first_distinct,
    merge_values,
    version_key,
)
from brutal_sql.runtime.pipeline_steps import (
    agg_words,
    has_agg_slot,
    unique_words,
    where_reading,
)
from brutal_sql.scoring.retrieve import Match

GRAPH = shop_graph()
MATCH = Match(FULL_ORDERS, 0.5, 1)


def test_the_registry_holds_every_operator_in_stage_order() -> None:
    assert pipeline_registry(GRAPH).names() == STAGES


def test_merge_values_adds_new_slots_read_only() -> None:
    merged = merge_values({"value1": 5}, {"value2": 2})
    assert merged == {"value1": 5, "value2": 2}
    with pytest.raises(TypeError):
        merged["value3"] = 1  # type: ignore[index]


def test_merge_values_refuses_a_slot_bound_twice_without_its_value() -> None:
    with pytest.raises(OperatorError, match="value1") as raised:
        merge_values({"value1": 5}, {"value1": 777})
    assert "777" not in str(raised.value), "the message must not repeat a value"


def test_add_not_applicable_lists_each_name_once() -> None:
    assert add_not_applicable((), "where") == ("where",)
    assert add_not_applicable(("where",), "where") == ("where",)


def test_a_version_with_an_open_slot_is_not_runnable() -> None:
    assert Version(FULL_ORDERS, (MATCH,)).is_runnable
    assert not Version(AGG_BY_STATUS, (MATCH,)).is_runnable
    assert not Version(SEMI_ORDERS, (MATCH,)).is_runnable
    bound = Version(SEMI_ORDERS, (MATCH,), bound_values=MappingProxyType({"value1": 1}))
    assert bound.is_runnable


def test_agg_fill_is_not_counted_and_steps_keep_their_words() -> None:
    words = (MatchedWords("the most", 4, 12),)
    steps = (Step("agg_fill", words, "max"), Step("order_limit", ()))
    version = Version(FULL_ORDERS, (MATCH,), steps)
    assert version.operator_count == 1
    assert version.operators == ("agg_fill", "order_limit")
    assert version.used_words == words
    assert steps[0].matched_text == ("the most",)


def test_equal_versions_are_kept_once_and_the_limit_cuts() -> None:
    plain = Version(FULL_ORDERS, (MATCH,))
    other = Version(AGG_BY_STATUS, (MATCH,))
    assert first_distinct([[plain, plain], [other]], 5) == [plain, other]
    assert first_distinct([[plain, other]], 1) == [plain]
    assert first_distinct([[plain, plain]], 1) == [plain]


def test_version_key_tells_bound_values_apart() -> None:
    one = Version(SEMI_ORDERS, (MATCH,), bound_values=MappingProxyType({"value1": 1}))
    two = Version(SEMI_ORDERS, (MATCH,), bound_values=MappingProxyType({"value1": 2}))
    assert version_key(one) != version_key(two)
    assert version_key(one) == version_key(one)


def test_agg_words_are_the_words_of_the_function_used() -> None:
    hints = [h for h in read_hints("the most orders") if h.operator == "agg_fill"]
    maximum = AggFillVersion(MappingProxyType({"agg1": "MAX"}), "max")
    total = AggFillVersion(MappingProxyType({"agg1": "SUM"}), "sum")
    assert [words.text for words in agg_words(maximum, hints)] == ["the most"]
    assert agg_words(total, hints) == ()


def test_has_agg_slot() -> None:
    assert has_agg_slot(AGG_BY_STATUS)
    assert not has_agg_slot(FULL_ORDERS)
    assert not has_agg_slot(SEMI_ORDERS)


def test_a_range_reading_applies_both_ends_with_shared_words() -> None:
    question = "orders with total amount between 5 and 10"
    low, high = extract_values(question, GRAPH)
    assert is_range_pair((low,), high)
    assert not is_range_pair((high,), low)
    assert not is_range_pair((low, high), high)
    reading = where_reading((low, high), question)
    assert len(reading.parameter_sets) == 2
    assert [words.text for words in reading.words] == ["between", "5", "10"]
    assert unique_words([low, low]) == unique_words([low])


def test_two_separate_comparisons_are_not_a_range() -> None:
    question = "orders with total amount at least 5 and discount at most 10"
    low, high = extract_values(question, GRAPH)
    assert not is_range_pair((low,), high)
