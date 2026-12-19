"""Unit tests for the explanation trail of a version (ANT-106); no database."""

from dataclasses import replace

import pytest

from brutal_sql.runtime.answer_trail import (
    ScoredSentence,
    Trail,
    TrailStep,
    build_trail,
)
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_pipeline import ORDERS
from brutal_sql.scoring.retrieve import Match

BASE = Match(ORDERS, 0.61, 1)
TOP_N = Step(
    "top_n_per_group",
    (MatchedWords("latest 2", 0, 8), MatchedWords("per customer", 16, 28)),
)
FINAL = replace(ORDERS, sentence="orders, latest 2 per customer.")


def test_trail_reads_base_then_each_operator_then_final() -> None:
    version = Version(FINAL, (BASE,), (TOP_N,))
    trail = build_trail(version, 0.84)
    assert trail.bases == (ScoredSentence(ORDERS.sentence, 0.61),)
    assert trail.steps == (TrailStep("top_n_per_group", ("latest 2", "per customer")),)
    assert trail.final == ScoredSentence(FINAL.sentence, 0.84)
    assert trail.trigger_words == ("latest 2", "per customer")
    assert trail.lines() == [
        f"base: {ORDERS.sentence} (0.610)",
        'operator: top_n_per_group from "latest 2", "per customer"',
        f"final: {FINAL.sentence} (0.840)",
    ]


def test_trail_names_asked_operators_that_did_not_apply() -> None:
    version = Version(ORDERS, (BASE,), (), not_applicable=("order_limit",))
    trail = build_trail(version, 0.5)
    assert trail.steps == ()
    assert trail.not_applicable == ("order_limit",)
    assert "asked for but not applied: order_limit" in trail.lines()


def test_a_bare_version_claims_no_operator() -> None:
    trail = build_trail(Version(ORDERS, (BASE,)), 0.61)
    assert trail.steps == () and trail.trigger_words == ()
    assert not any(line.startswith("operator:") for line in trail.lines())


def test_a_union_trail_lists_both_bases() -> None:
    other = Match(replace(ORDERS, candidate_id="b", sentence="customers."), 0.4, 2)
    trail = build_trail(Version(ORDERS, (BASE, other), ()), 0.7)
    assert [base.sentence for base in trail.bases] == [ORDERS.sentence, "customers."]


def test_step_variant_and_wordless_step_are_described() -> None:
    assert TrailStep("agg_fill", (), "sum").describe() == "agg_fill:sum"
    assert TrailStep("where", ("5",)).describe() == 'where from "5"'


def test_trail_without_steps_has_no_trigger_words() -> None:
    trail = Trail((), (), ScoredSentence("orders.", 0.2))
    assert trail.trigger_words == ()
    assert trail.lines() == ["final: orders. (0.200)"]


@pytest.mark.parametrize(
    "version, score", [(None, 0.5), (ORDERS, 0.5), (Version(ORDERS, (BASE,)), "0.5")]
)
def test_build_trail_refuses_what_is_not_a_version_and_score(
    version: object, score: object
) -> None:
    with pytest.raises(TypeError, match="Version and its float score"):
        build_trail(version, score)
