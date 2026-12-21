"""Tests for covers_hints: did a version use every asked phrase? (ANT-106)."""

import pytest

from brutal_sql.runtime import read_hints
from brutal_sql.runtime.answer import AnswerError, covers_hints
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_pipeline import ORDERS, expand
from brutal_sql.scoring.retrieve import Match

BASE = Match(ORDERS, 0.5, 1)
LATEST_2 = MatchedWords("latest 2", 0, 8)


def with_steps(*steps: Step) -> Version:
    return Version(ORDERS, (BASE,), steps)


def test_a_phrase_used_whole_by_another_operator_is_covered() -> None:
    hints = read_hints("latest 2 orders")
    assert {hint.operator for hint in hints} >= {"order_limit", "top_n_per_group"}
    assert covers_hints(with_steps(Step("order_limit", (LATEST_2,))), hints)


def test_a_reading_with_an_unused_span_is_not_covered() -> None:
    """top_n_per_group's ("latest 2", "per employee"): only "latest 2" used."""
    hints = read_hints("latest 2 orders per employee")
    assert not covers_hints(with_steps(Step("order_limit", (LATEST_2,))), hints)


def test_a_version_with_no_step_covers_no_asked_phrase() -> None:
    assert not covers_hints(with_steps(), read_hints("latest 2 orders"))


def test_no_hints_are_always_covered() -> None:
    assert covers_hints(with_steps(), read_hints("customers and their orders"))


def test_agg_fill_hints_are_not_asked_phrases() -> None:
    hints = [h for h in read_hints("total amount of orders") if h.operator]
    assert hints and all(hint.operator == "agg_fill" for hint in hints)
    assert covers_hints(with_steps(), hints)


def test_a_reading_that_applied_only_on_another_branch_does_not_count() -> None:
    """For "latest 2 orders per customer" the order_limit branch is not
    covered, though top_n_per_group applied on its own branch."""
    question = "latest 2 orders per customer"
    hints = read_hints(question)
    versions = {v.operators: v for v in expand(question, ORDERS)}
    assert covers_hints(versions[("top_n_per_group",)], hints)
    assert not covers_hints(versions[("order_limit",)], hints)
    assert not covers_hints(versions[()], hints)


@pytest.mark.parametrize("version", [None, ORDERS, "version"])
def test_covers_hints_refuses_what_is_not_a_version(version: object) -> None:
    with pytest.raises(AnswerError, match="Version"):
        covers_hints(version, [])


@pytest.mark.parametrize("hints", [None, "latest", [LATEST_2]])
def test_covers_hints_refuses_what_is_not_hints(hints: object) -> None:
    with pytest.raises(AnswerError, match="hints must be"):
        covers_hints(with_steps(), hints)
