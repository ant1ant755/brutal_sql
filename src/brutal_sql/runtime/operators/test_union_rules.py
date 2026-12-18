"""Tests for two UNION rules in isolation (ANT-104, review 1): the second
part's negation and the same root."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operators.test_union import (
    OPERATOR,
    WITH_COMPLAINTS,
    WITH_ORDERS,
    WITHOUT_COMPLAINTS,
    union_parameters,
)
from brutal_sql.runtime.operators.union import can_pair
from brutal_sql.runtime.operators.union_shape import UnionShape
from brutal_sql.runtime.operators.union_words import branch_negation

UNCLEAR = [
    " made a complaint that was not resolved",
    " made a complaint, not counting refunds",
    " made a complaint about an order that was not shipped",
    " made a complaint about a product not in stock",
    " made no complaint",
    " never made a complaint that was not resolved",
]


@pytest.mark.parametrize(
    "text",
    [
        " never made a complaint",
        " did not make a complaint",
        " didn't make a complaint",
        " who has not made a complaint",
        " that hasn’t made a complaint",
    ],
)
def test_a_negation_that_opens_the_part_negates_its_verb(text: str) -> None:
    assert branch_negation(text) is True


def test_a_part_without_a_negation_is_not_negated() -> None:
    assert branch_negation(" made a complaint") is False
    assert branch_negation(" made a complaint about a notebook") is False


@pytest.mark.parametrize("text", UNCLEAR)
def test_a_negation_elsewhere_in_the_part_cannot_be_read(text: str) -> None:
    assert branch_negation(text) is None


@pytest.mark.parametrize("text", UNCLEAR)
def test_a_negation_that_qualifies_something_else_builds_no_union(
    text: str,
) -> None:
    question = "Customers who placed an order or" + text
    for other in (WITH_COMPLAINTS, WITHOUT_COMPLAINTS):
        assert not OPERATOR.applies_to(WITH_ORDERS, union_parameters(other, question))


def test_a_governing_negation_still_takes_the_not_exists_candidate() -> None:
    question = "Customers who placed an order or didn't make a complaint"
    assert OPERATOR.applies_to(
        WITH_ORDERS, union_parameters(WITHOUT_COMPLAINTS, question)
    )


def shape(candidate: Candidate, root: str) -> UnionShape:
    """Return a shape of candidate with this root and one EXISTS table."""
    return UnionShape(candidate, root, frozenset({"orders"}), False)


def test_two_shapes_that_differ_only_in_their_root_are_never_paired() -> None:
    first, second = shape(WITH_ORDERS, "customer"), shape(WITH_COMPLAINTS, "customer")
    assert can_pair(first, second)
    assert not can_pair(first, dataclasses.replace(second, root="orders"))
    assert not can_pair(dataclasses.replace(first, root="orders"), second)
