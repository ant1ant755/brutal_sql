"""Tests for the operator pipeline (ANT-105), on a hand-built shop graph."""

import logging

import pytest

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.runtime import extract_values, read_hints
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    ORDERS_FROM,
    orders_candidate,
    shop_graph,
)
from brutal_sql.runtime.pipeline import STAGES, expand_candidates
from brutal_sql.runtime.pipeline_model import PipelineLimits, Version
from brutal_sql.scoring.retrieve import Match

GRAPH = shop_graph()
ORDERS = orders_candidate("id", "customer_id", "ordered_at", "total_amount")
AGG_BY_CUSTOMER = Candidate(
    candidate_id="orders[]/g5/r:orders",
    sentence="orders, aggregate of total amount, by customer id.",
    sql_template='SELECT "orders"."customer_id", {agg1}("orders"."total_amount") '
    f'AS "agg1"\n{ORDERS_FROM}\nGROUP BY "orders"."customer_id"',
    slots=("agg1",),
    tree_key="orders[]",
    shape_id="orders[]/g5",
    output_columns=("orders.customer_id", "agg1"),
)
FILTER_AND_TOP_N = "latest 2 orders per customer with total amount more than 5"


def matches(*candidates: Candidate) -> list[Match]:
    """Return the candidates as retrieved matches, best first."""
    return [Match(c, 0.9 - rank / 10, rank) for rank, c in enumerate(candidates, 1)]


def expand(
    question: str, *candidates: Candidate, limits: PipelineLimits | None = None
) -> list[Version]:
    """Return the pipeline's versions of the candidates for the question."""
    hints = read_hints(question)
    values = extract_values(question, GRAPH, hints)
    return expand_candidates(
        question, matches(*candidates), hints, values, graph=GRAPH, limits=limits
    )


def by_operators(versions: list[Version]) -> dict[tuple[str, ...], Version]:
    """Return the versions by their operators, in order."""
    return {version.operators: version for version in versions}


def test_filter_and_latest_2_per_customer_applies_where_before_top_n() -> None:
    versions = by_operators(expand(FILTER_AND_TOP_N, ORDERS))
    ranked = versions[("where", "top_n_per_group")]
    lines = ranked.candidate.sql_template.split("\n")
    assert lines.index('WHERE "orders"."total_amount" {op1} {value1}') < lines.index(
        ') AS "ranked"'
    )
    assert lines[-1] == 'WHERE "ranked"."rn" {op2} {value2}'
    assert dict(ranked.bound_values) == {"value1": 5, "value2": 2}
    assert ("top_n_per_group", "where") not in versions


def test_each_version_records_operators_and_hint_words() -> None:
    versions = by_operators(expand(FILTER_AND_TOP_N, ORDERS))
    where, top_n = versions[("where", "top_n_per_group")].steps
    assert where.matched_text == ("more than", "5")
    assert top_n.matched_text == ("latest 2", "per customer")
    ordered = versions[("where", "order_limit")]
    assert ordered.steps[1].matched_text == ("latest 2",)
    assert ordered.candidate.candidate_id.endswith("+where+order_limit")


def test_every_operator_also_gives_a_version_without_it() -> None:
    versions = by_operators(expand(FILTER_AND_TOP_N, ORDERS))
    assert set(versions) == {
        (),
        ("where",),
        ("order_limit",),
        ("top_n_per_group",),
        ("where", "order_limit"),
        ("where", "top_n_per_group"),
    }
    assert versions[()].candidate == ORDERS


def test_one_phrase_never_drives_two_operators() -> None:
    for version in expand(FILTER_AND_TOP_N, ORDERS):
        assert {"order_limit", "top_n_per_group"} - set(version.operators)
        spans = version.used_words
        assert len(spans) == len(set(spans))


def test_the_most_gives_agg_fill_max_and_order_limit_versions() -> None:
    question = "the customer with the most orders"
    versions = expand(question, COUNT_BY_CUSTOMER, AGG_BY_CUSTOMER)
    ids = [version.candidate.candidate_id for version in versions]
    assert f"{COUNT_BY_CUSTOMER.candidate_id}+order_limit" in ids
    assert f"{AGG_BY_CUSTOMER.candidate_id}+agg_fill:max" in ids
    assert f"{AGG_BY_CUSTOMER.candidate_id}+agg_fill:sum+order_limit" in ids
    maximum = next(v for v in versions if v.candidate.candidate_id.endswith(":max"))
    assert maximum.steps[0].matched_text == ("the most",)
    assert "order_limit" not in maximum.operators


def test_sum_alone_is_never_a_version_of_the_most() -> None:
    versions = expand("the customer with the most orders", AGG_BY_CUSTOMER)
    assert all(not v.candidate.candidate_id.endswith(":sum") for v in versions)
    limited = expand(
        "the customer with the most orders",
        AGG_BY_CUSTOMER,
        limits=PipelineLimits(max_operators=1),
    )
    assert [v.operators for v in limited] == [
        ("agg_fill", "order_limit"),
        ("agg_fill",),
    ]


def test_an_unhinted_agg_slot_gives_every_function_and_no_open_slot() -> None:
    versions = expand("orders by status", AGG_BY_STATUS)
    variants = [version.steps[0].variant for version in versions]
    assert variants == ["sum", "avg", "min", "max"]
    assert all(version.steps[0].words == () for version in versions)
    assert all(version.is_runnable for version in versions)


def test_no_version_has_more_than_max_operators() -> None:
    question = f"{FILTER_AND_TOP_N} placed after 2026-01-01"
    default = expand(question, ORDERS)
    assert max(version.operator_count for version in default) == 2
    three = expand(question, ORDERS, limits=PipelineLimits(max_operators=3))
    assert ("where", "where", "top_n_per_group") in {v.operators for v in three}
    one = expand(question, ORDERS, limits=PipelineLimits(max_operators=1))
    assert max(version.operator_count for version in one) == 1


def test_agg_fill_is_not_counted_as_an_operator() -> None:
    question = "status with the highest total amount more than 5"
    versions = expand(question, AGG_BY_STATUS, limits=PipelineLimits(1))
    assert any(v.operators == ("where", "agg_fill") for v in versions)
    assert all(version.operator_count <= 1 for version in versions)


def test_versions_are_cut_at_the_limit_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="brutal_sql.runtime.pipeline_model"):
        versions = expand(
            FILTER_AND_TOP_N, ORDERS, limits=PipelineLimits(max_runtime_versions=4)
        )
    assert [version.operators for version in versions] == [
        ("order_limit",),
        ("top_n_per_group",),
        ("where", "order_limit"),
        ("where", "top_n_per_group"),
    ]
    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "6 versions, more than 4" in message
    assert "latest" not in message and "customer" not in message


def test_the_cut_drops_bare_versions_before_fully_applied_ones() -> None:
    limits = PipelineLimits(max_runtime_versions=3)
    versions = expand(FILTER_AND_TOP_N, ORDERS, AGG_BY_CUSTOMER, limits=limits)
    assert {v.operators for v in versions} == {
        ("where", "order_limit"),
        ("where", "top_n_per_group"),
        ("where", "agg_fill"),
    }
    assert [version.base.rank for version in versions] == [1, 1, 2]


def test_both_readings_of_above_average_and_the_highest_are_kept() -> None:
    question = "orders with total amount above average and the highest total amount"
    versions = expand(question, ORDERS)
    compared = [v for v in versions if v.operators == ("compare_overall",)]
    conditions = sorted(v.candidate.sql_template.split("\n")[-1] for v in compared)
    assert len(compared) == 2
    assert '"total_amount" = (SELECT MAX(' in conditions[0]
    assert '"total_amount" > (SELECT AVG(' in conditions[1]
    ids = {version.candidate.candidate_id for version in compared}
    assert len(ids) == 1


def test_no_warning_at_or_under_the_limit(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        versions = expand(
            FILTER_AND_TOP_N, ORDERS, limits=PipelineLimits(max_runtime_versions=6)
        )
    assert len(versions) == 6
    assert caplog.records == []


def test_operators_that_do_not_apply_are_listed() -> None:
    no_date = orders_candidate("id", "customer_id", "total_amount")
    (version,) = expand("latest 2 orders per customer", no_date)
    assert version.operators == ()
    assert version.not_applicable == ("top_n_per_group", "order_limit")


def test_versions_are_runnable_with_bound_values() -> None:
    for version in expand(FILTER_AND_TOP_N, ORDERS, AGG_BY_STATUS):
        filled = fill_candidate(version.candidate, values=dict(version.bound_values))
        assert filled.parameters == dict(version.bound_values)
        assert "5" not in filled.sql


def test_steps_follow_the_fixed_order() -> None:
    question = "the status with the highest total amount more than 5"
    for version in expand(question, AGG_BY_STATUS, ORDERS, COUNT_BY_CUSTOMER):
        positions = [STAGES.index(operator) for operator in version.operators]
        assert positions == sorted(positions)


def test_a_question_with_no_hints_gives_the_matches_as_they_are() -> None:
    versions = expand("orders", ORDERS, COUNT_BY_CUSTOMER)
    assert [version.candidate for version in versions] == [ORDERS, COUNT_BY_CUSTOMER]
    assert all(version.steps == () for version in versions)
    assert [version.base.rank for version in versions] == [1, 2]


def test_a_match_retrieved_twice_is_listed_once() -> None:
    assert len(expand("orders", ORDERS, ORDERS)) == 1


def test_no_matches_gives_no_versions() -> None:
    assert expand(FILTER_AND_TOP_N) == []


@pytest.mark.parametrize(
    "arguments",
    [
        {"question": None},
        {"matches": [ORDERS]},
        {"hints": ["latest"]},
        {"values": [5]},
        {"graph": "shop"},
        {"limits": {"max_operators": 2}},
    ],
)
def test_wrong_argument_types_raise(arguments: dict[str, object]) -> None:
    call: dict[str, object] = {
        "question": "orders",
        "matches": matches(ORDERS),
        "hints": [],
        "values": [],
        "graph": GRAPH,
        "limits": None,
    }
    call.update(arguments)
    question, found, hints, values = (
        call.pop(key) for key in ("question", "matches", "hints", "values")
    )
    with pytest.raises(OperatorError):
        expand_candidates(question, found, hints, values, **call)  # type: ignore


@pytest.mark.parametrize(
    "limits",
    [{"max_operators": 0}, {"max_runtime_versions": 0}, {"max_operators": True}],
)
def test_limits_must_be_whole_numbers_of_at_least_1(limits: dict[str, object]) -> None:
    with pytest.raises(OperatorError):
        PipelineLimits(**limits)  # type: ignore[arg-type]


def test_default_limits_are_2_operators_and_200_versions() -> None:
    assert PipelineLimits() == PipelineLimits(2, 200)
