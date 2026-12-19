"""Tests for the pipeline's records and step helpers (ANT-105)."""

import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import OperatorRegistry, extract_values, read_hints
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
)
from brutal_sql.runtime.operators.agg_fill import AggFillVersion
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    FULL_ORDERS,
    ORDERS_FROM,
    SEMI_ORDERS,
    shop_graph,
)
from brutal_sql.runtime.pipeline import STAGES, expand_candidates, pipeline_registry
from brutal_sql.runtime.pipeline_hints import is_range_pair
from brutal_sql.runtime.pipeline_model import (
    PipelineLimits,
    Step,
    Version,
    add_not_applicable,
    merge_values,
    strength_order,
    strongest_distinct,
    version_key,
)
from brutal_sql.runtime.pipeline_steps import (
    StepRunner,
    agg_words,
    has_agg_slot,
    parameters_for,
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


def test_equal_versions_are_kept_once() -> None:
    plain = Version(FULL_ORDERS, (MATCH,))
    other = Version(AGG_BY_STATUS, (MATCH,))
    assert strongest_distinct([[plain, plain], [other]], 5) == [plain, other]
    assert strongest_distinct([[plain, plain]], 1) == [plain]


def test_the_cut_keeps_the_most_applied_versions_in_their_order() -> None:
    plain = Version(FULL_ORDERS, (MATCH,))
    one = Version(
        SEMI_ORDERS, (MATCH,), (Step("where", ()),), MappingProxyType({"value1": 1})
    )
    two = dataclasses.replace(one, steps=(Step("where", ()), Step("order_limit", ())))
    two = dataclasses.replace(two, bound_values=MappingProxyType({"value1": 2}))
    assert strength_order([plain, one, two]) == [2, 1, 0]
    assert strongest_distinct([[plain, one, two]], 2) == [one, two]


def test_a_better_ranked_match_wins_a_tie() -> None:
    first = Version(FULL_ORDERS, (Match(FULL_ORDERS, 0.9, 1),))
    second = Version(AGG_BY_STATUS, (Match(AGG_BY_STATUS, 0.8, 2),))
    assert strongest_distinct([[second, first]], 1) == [first]


def test_versions_with_the_same_id_but_different_sql_are_both_kept() -> None:
    plain = Version(FULL_ORDERS, (MATCH,))
    changed = dataclasses.replace(
        FULL_ORDERS, sql_template=FULL_ORDERS.sql_template + "\nORDER BY 1"
    )
    other = Version(changed, (MATCH,))
    assert strongest_distinct([[plain, other]], 5) == [plain, other]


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


THREE_SLOTS = Candidate(
    candidate_id="orders[]/g9/r:orders",
    sentence="orders, aggregates of total amount and discount, by status.",
    sql_template='SELECT "orders"."status", {agg1}("orders"."total_amount") AS "agg1", '
    '{agg2}("orders"."discount") AS "agg2", {agg3}("orders"."total_amount") AS '
    f'"agg3"\n{ORDERS_FROM}\nGROUP BY "orders"."status"',
    slots=("agg1", "agg2", "agg3"),
    tree_key="orders[]",
    shape_id="orders[]/g9",
    output_columns=("orders.status", "agg1", "agg2", "agg3"),
)


def test_fill_aggregates_fills_each_way_and_keeps_a_plain_candidate() -> None:
    runner = StepRunner(pipeline_registry(GRAPH), PipelineLimits())
    parameters = parameters_for("orders by status", [])
    filled = runner.fill_aggregates(Version(AGG_BY_STATUS, (MATCH,)), parameters, [])
    assert [version.steps[0].variant for version in filled] == [
        "sum",
        "avg",
        "min",
        "max",
    ]
    plain = Version(FULL_ORDERS, (MATCH,))
    assert runner.fill_aggregates(plain, parameters, []) == [plain]


def test_fill_aggregates_with_no_version_lists_agg_fill_not_applicable() -> None:
    runner = StepRunner(pipeline_registry(GRAPH), PipelineLimits())
    parameters = parameters_for("orders by status", [])
    (kept,) = runner.fill_aggregates(Version(THREE_SLOTS, (MATCH,)), parameters, [])
    assert kept.candidate == THREE_SLOTS
    assert kept.not_applicable == ("agg_fill",)
    assert not kept.is_runnable
    found = [Match(THREE_SLOTS, 0.5, 1)]
    assert expand_candidates("orders by status", found, [], [], graph=GRAPH) == []


class NotAggFill(Operator):
    """An operator registered under AGG fill's name by mistake."""

    name = "agg_fill"

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Never applies."""
        return False

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Never called."""
        raise OperatorError("not used")


def test_fill_aggregates_refuses_an_agg_fill_that_is_not_agg_fill() -> None:
    registry = OperatorRegistry()
    registry.register(NotAggFill())
    runner = StepRunner(registry, PipelineLimits())
    with pytest.raises(OperatorError, match="AggFillOperator"):
        runner.fill_aggregates(Version(AGG_BY_STATUS, (MATCH,)), {}, [])


def test_parameters_for_passes_the_question_and_its_hints() -> None:
    hints = read_hints("the most orders")
    parameters = parameters_for("the most orders", hints)
    assert parameters == {"question": "the most orders", "hints": hints}
    assert parameters_for("orders", []) == {"question": "orders", "hints": []}
