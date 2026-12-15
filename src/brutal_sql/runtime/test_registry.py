"""Tests for the operator registry (ANT-92)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.candidates.test_model import AGGREGATION, PLAIN
from brutal_sql.runtime import (
    IdentityOperator,
    Operator,
    OperatorError,
    OperatorParameters,
    OperatorRegistry,
    Rewrite,
)
from brutal_sql.runtime.test_operator import LimitOperator


class SpyOperator(Operator):
    """A test operator that never applies and records every call to it."""

    name = "spy"

    def __init__(self) -> None:
        self.rewrite_calls: list[str] = []
        self.apply_calls: list[str] = []
        self.applies_to_calls: list[str] = []

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Record the call; return False: this operator applies to no candidate."""
        self.applies_to_calls.append(candidate.candidate_id)
        return False

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Record the call; the registry helper must never get here."""
        self.rewrite_calls.append(candidate.candidate_id)
        return Rewrite(candidate.sql_template, (), (), "spied")

    def apply(self, candidate: Candidate, parameters: OperatorParameters) -> Candidate:
        """Record the call, then apply as usual."""
        self.apply_calls.append(candidate.candidate_id)
        return super().apply(candidate, parameters)


def registry_of(*operators: Operator) -> OperatorRegistry:
    """Return a registry holding the given operators."""
    registry = OperatorRegistry()
    for operator in operators:
        registry.register(operator)
    return registry


def test_registered_operators_are_found_by_name_in_order() -> None:
    identity, limit = IdentityOperator(), LimitOperator()
    registry = registry_of(identity, limit)
    assert registry.names() == ("identity", "limit")
    assert registry.get("identity") is identity and registry.get("limit") is limit


def test_new_registry_is_empty() -> None:
    assert OperatorRegistry().names() == ()


def test_registering_two_operators_with_the_same_name_raises() -> None:
    registry = registry_of(IdentityOperator())
    with pytest.raises(OperatorError, match="already registered"):
        registry.register(IdentityOperator())
    assert registry.names() == ("identity",)


def test_registries_do_not_share_operators() -> None:
    registry_of(IdentityOperator())
    assert registry_of(IdentityOperator()).names() == ("identity",)


@pytest.mark.parametrize("name", ["", "Limit", "order by", "1st", "top-n", "a+b", 7])
def test_registering_a_bad_name_raises(name: object) -> None:
    operator = IdentityOperator()
    operator.name = name  # type: ignore[assignment]
    with pytest.raises(OperatorError, match="name"):
        OperatorRegistry().register(operator)


@pytest.mark.parametrize("operator", [None, "identity", IdentityOperator])
def test_registering_a_non_operator_raises(operator: object) -> None:
    with pytest.raises(OperatorError, match="expected an Operator"):
        OperatorRegistry().register(operator)  # type: ignore[arg-type]


def test_unknown_name_raises() -> None:
    with pytest.raises(OperatorError, match="no operator named 'sort'"):
        registry_of(IdentityOperator()).get("sort")


def test_helper_applies_an_operator_that_applies() -> None:
    result = registry_of(LimitOperator()).apply_if_applicable("limit", PLAIN, {"n": 3})
    assert result is not None and result.candidate_id == f"{PLAIN.candidate_id}+limit"


def test_helper_never_applies_an_operator_that_does_not_apply() -> None:
    spy = SpyOperator()
    registry = registry_of(spy)
    for candidate in (PLAIN, AGGREGATION):
        assert registry.apply_if_applicable("spy", candidate, {}) is None
    assert spy.rewrite_calls == [] and spy.apply_calls == []
    assert spy.applies_to_calls == [PLAIN.candidate_id, AGGREGATION.candidate_id]


def test_helper_skips_a_candidate_the_operator_does_not_apply_to() -> None:
    registry = registry_of(LimitOperator())
    assert registry.apply_if_applicable("limit", AGGREGATION, {"n": 3}) is None


def test_helper_raises_for_an_unknown_name() -> None:
    with pytest.raises(OperatorError, match="no operator named"):
        OperatorRegistry().apply_if_applicable("limit", PLAIN, {"n": 3})


def test_applicable_lists_only_operators_that_apply() -> None:
    identity, limit, spy = IdentityOperator(), LimitOperator(), SpyOperator()
    registry = registry_of(identity, limit, spy)
    assert registry.applicable(PLAIN, {"n": 3}) == (identity, limit)
    assert registry.applicable(PLAIN, {}) == (identity,)
    assert registry.applicable(AGGREGATION, {"n": 3}) == (identity,)
    assert spy.rewrite_calls == []


class CountingIdentity(IdentityOperator):
    """Identity that counts its applies_to checks."""

    name = "counting"

    def __init__(self) -> None:
        self.checks = 0

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Count the check, then apply to every candidate."""
        self.checks += 1
        return True


def test_helper_checks_applies_to_once() -> None:
    counting = CountingIdentity()
    result = registry_of(counting).apply_if_applicable("counting", PLAIN, {})
    assert result is not None and counting.checks == 1


@pytest.mark.parametrize("candidate", [None, "a candidate", {"sentence": "x."}])
def test_registry_helpers_reject_a_non_candidate(candidate: object) -> None:
    registry = registry_of(LimitOperator())
    with pytest.raises(OperatorError, match="expected a Candidate"):
        registry.applicable(candidate, {"n": 3})  # type: ignore[arg-type]
    with pytest.raises(OperatorError, match="expected a Candidate"):
        registry.apply_if_applicable("limit", candidate, {})  # type: ignore[arg-type]


def test_registry_helpers_reject_parameters_that_are_not_a_mapping() -> None:
    registry = registry_of(LimitOperator())
    with pytest.raises(OperatorError, match="mapping"):
        registry.applicable(PLAIN, [("n", 3)])  # type: ignore[arg-type]
    with pytest.raises(OperatorError, match="mapping"):
        registry.apply_if_applicable("limit", PLAIN, "n=3")  # type: ignore[arg-type]
