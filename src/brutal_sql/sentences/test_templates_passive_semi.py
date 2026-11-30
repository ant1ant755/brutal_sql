"""Tests for phrase_join: SEMI edges with a passive verb read "who were"."""

import pytest

from brutal_sql.graph.join_tree import JoinType
from brutal_sql.sentences import (
    SentenceTemplateError,
    is_passive_verb,
    phrase_edge,
    phrase_join,
)


def test_passive_semi_reads_who_were() -> None:
    assert phrase_join(JoinType.SEMI, "employee", "managed by", "managers") == (
        "employee who were managed by managers"
    )


def test_passive_semi_accepts_the_join_type_value_as_text() -> None:
    assert phrase_join("semi", "orders", "placed by", "customer") == (
        "orders who were placed by customer"
    )


def test_active_semi_keeps_the_semi_template() -> None:
    assert phrase_join(JoinType.SEMI, "customer", "placed", "orders") == (
        "customer who placed orders"
    )


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT, JoinType.ANTI])
def test_other_join_types_match_phrase_edge(join_type: JoinType) -> None:
    words = ("orders", "placed by", "customer")
    assert phrase_join(join_type, *words) == phrase_edge(join_type, *words)


@pytest.mark.parametrize(
    ("verb", "expected"),
    [("placed by", True), ("managed by ", True), ("placed", False), ("bypass", False)],
)
def test_is_passive_verb(verb: str, expected: bool) -> None:
    assert is_passive_verb(verb) is expected


@pytest.mark.parametrize("verb", ["", "  ", None, 3])
def test_is_passive_verb_rejects_blank_or_non_text(verb: object) -> None:
    with pytest.raises(SentenceTemplateError, match="^verb must be"):
        is_passive_verb(verb)  # type: ignore[arg-type]


def test_phrase_join_rejects_an_unknown_join_type() -> None:
    with pytest.raises(SentenceTemplateError, match="unknown join type"):
        phrase_join("cross", "orders", "placed by", "customer")


@pytest.mark.parametrize(
    ("parent", "child", "name"), [("", "customer", "parent"), ("orders", None, "child")]
)
def test_passive_semi_rejects_blank_words(
    parent: object, child: object, name: str
) -> None:
    with pytest.raises(SentenceTemplateError, match=f"^{name} must be"):
        phrase_join("semi", parent, "placed by", child)  # type: ignore[arg-type]
