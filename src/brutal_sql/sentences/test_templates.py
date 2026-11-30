"""Tests for the sentence templates of each join type."""

import pytest

from brutal_sql.graph.join_tree import JoinType
from brutal_sql.sentences import (
    EDGE_TEMPLATES,
    SentenceTemplateError,
    phrase_edge,
    phrase_table,
)


@pytest.mark.parametrize(
    ("join_type", "expected"),
    [
        (JoinType.INNER, "customer placed orders"),
        (JoinType.LEFT, "customer, with orders placed if any"),
        (JoinType.ANTI, "customer not placed orders"),
        (JoinType.SEMI, "customer who placed orders"),
    ],
)
def test_phrase_edge_gives_each_row_of_the_template_table(
    join_type: JoinType, expected: str
) -> None:
    assert phrase_edge(join_type, "customer", "placed", "orders") == expected


def test_phrase_table_gives_the_one_table_row() -> None:
    assert phrase_table("customer") == "customer"


def test_every_join_type_has_a_template() -> None:
    assert set(EDGE_TEMPLATES) == set(JoinType)


def test_every_template_uses_parent_verb_and_child() -> None:
    for template in EDGE_TEMPLATES.values():
        for placeholder in ("{parent}", "{verb}", "{child}"):
            assert template.count(placeholder) == 1


def test_templates_cannot_be_changed_at_runtime() -> None:
    with pytest.raises(TypeError):
        EDGE_TEMPLATES[JoinType.INNER] = "{parent}"  # type: ignore[index]


def test_phrase_edge_accepts_the_join_type_value_as_text() -> None:
    assert phrase_edge("anti", "customer", "placed", "orders") == (
        "customer not placed orders"
    )


def test_phrase_edge_uses_the_verb_exactly_as_given() -> None:
    assert phrase_edge(JoinType.INNER, "orders", "placed by", "customer") == (
        "orders placed by customer"
    )


def test_phrase_edge_uses_a_mirror_role_name_as_given() -> None:
    assert phrase_edge(JoinType.SEMI, "employee", "managed by", "managers") == (
        "employee who managed by managers"
    )


@pytest.mark.parametrize("join_type", ["cross", "INNER", "", None, 1])
def test_phrase_edge_rejects_an_unknown_join_type(join_type: object) -> None:
    with pytest.raises(SentenceTemplateError, match="unknown join type"):
        phrase_edge(join_type, "customer", "placed", "orders")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("parent", "verb", "child", "name"),
    [
        ("", "placed", "orders", "parent"),
        ("customer", "  ", "orders", "verb"),
        ("customer", "placed", None, "child"),
        (3, "placed", "orders", "parent"),
    ],
)
def test_phrase_edge_rejects_blank_or_non_text_words(
    parent: object, verb: object, child: object, name: str
) -> None:
    with pytest.raises(SentenceTemplateError, match=f"^{name} must be"):
        phrase_edge(JoinType.INNER, parent, verb, child)  # type: ignore[arg-type]


@pytest.mark.parametrize("table", ["", "   ", None, 7])
def test_phrase_table_rejects_blank_or_non_text_table(table: object) -> None:
    with pytest.raises(SentenceTemplateError, match="^table must be"):
        phrase_table(table)  # type: ignore[arg-type]


def test_sentence_template_error_is_a_value_error() -> None:
    assert issubclass(SentenceTemplateError, ValueError)
