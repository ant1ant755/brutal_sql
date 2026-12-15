"""Tests for the identity operator (ANT-92)."""

import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.candidates.test_model import AGGREGATION, PLAIN
from brutal_sql.runtime import IdentityOperator, OperatorError
from brutal_sql.runtime.test_operator import MORE_THAN


@pytest.mark.parametrize("base", [PLAIN, AGGREGATION, MORE_THAN])
def test_identity_returns_an_equal_candidate_with_a_new_id(base: Candidate) -> None:
    result = IdentityOperator().apply(base, {})
    assert result.candidate_id == f"{base.candidate_id}+identity"
    assert dataclasses.replace(result, candidate_id=base.candidate_id) == base


@pytest.mark.parametrize("base", [PLAIN, AGGREGATION, MORE_THAN])
def test_identity_applies_to_every_candidate(base: Candidate) -> None:
    assert IdentityOperator().applies_to(base, {})


def test_identity_ignores_its_parameters() -> None:
    assert IdentityOperator().apply(PLAIN, {"n": 3}) == IdentityOperator().apply(
        PLAIN, {}
    )


def test_identity_rejects_a_non_candidate() -> None:
    with pytest.raises(OperatorError, match="expected a Candidate"):
        IdentityOperator().apply("SELECT 1", {})  # type: ignore[arg-type]
