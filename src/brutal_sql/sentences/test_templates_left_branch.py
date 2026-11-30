"""Tests for phrase_left_branch and verb stripping in phrase_join."""

import pytest

from brutal_sql.graph.join_tree import JoinType
from brutal_sql.sentences import (
    LEFT_BRANCH_TEMPLATE,
    SentenceTemplateError,
    phrase_join,
    phrase_left_branch,
)


def test_left_branch_keeps_the_verb_next_to_the_child() -> None:
    phrase = phrase_left_branch(
        "orders", "received", "complaints", "complaints filed by customer"
    )
    assert phrase == (
        "orders, with complaints received if any, complaints filed by customer"
    )


def test_left_branch_template_uses_each_placeholder_once() -> None:
    for placeholder in ("{parent}", "{verb}", "{child}", "{branches}"):
        assert LEFT_BRANCH_TEMPLATE.count(placeholder) == 1


def test_left_branch_strips_spaces_around_the_verb() -> None:
    assert phrase_left_branch("orders", " received ", "complaints", "x") == (
        "orders, with complaints received if any, x"
    )


@pytest.mark.parametrize(
    ("words", "name"),
    [
        (("", "received", "complaints", "x"), "parent"),
        (("orders", " ", "complaints", "x"), "verb"),
        (("orders", "received", None, "x"), "child"),
        (("orders", "received", "complaints", ""), "branches"),
    ],
)
def test_left_branch_rejects_blank_words(words: tuple[object, ...], name: str) -> None:
    with pytest.raises(SentenceTemplateError, match=f"^{name} must be"):
        phrase_left_branch(*words)  # type: ignore[arg-type]


@pytest.mark.parametrize("join_type", list(JoinType))
def test_phrase_join_strips_spaces_around_the_verb(join_type: JoinType) -> None:
    padded = phrase_join(join_type, "orders", " placed by ", "customer")
    assert padded == phrase_join(join_type, "orders", "placed by", "customer")
    assert "  " not in padded
