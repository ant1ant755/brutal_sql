"""Tests for the values a rewrite binds and apply_with_values (ANT-96)."""

import pytest

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.runtime import (
    Operator,
    OperatorError,
    OperatorParameters,
    OperatorRegistry,
    Rewrite,
)
from brutal_sql.runtime.test_operator import MORE_THAN, LimitOperator


class BindOperator(Operator):
    """A test operator: binds parameters["n"] to MORE_THAN's value1."""

    name = "bind"

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True for candidates with a value1 slot."""
        return "value1" in candidate.slots

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the candidate unchanged, with value1 bound to n."""
        return Rewrite(
            sql_template=candidate.sql_template,
            slots=candidate.slots,
            value_slots=candidate.value_slots,
            phrase="",
            bound_values=(("value1", parameters["n"]),),
        )


def test_apply_with_values_returns_the_rewrite_values() -> None:
    candidate, values = BindOperator().apply_with_values(MORE_THAN, {"n": 3})
    assert values == {"value1": 3}
    assert candidate.candidate_id == f"{MORE_THAN.candidate_id}+bind"
    assert fill_candidate(candidate, values=values).parameters == {"value1": 3}


def test_an_operator_that_binds_nothing_returns_no_values() -> None:
    plain = MORE_THAN.__class__(
        **{**MORE_THAN.__dict__, "slots": (), "value_slots": ()}
        | {"sql_template": 'SELECT "c"."id"\nFROM "s"."c" AS "c"'}
    )
    candidate, values = LimitOperator().apply_with_values(plain, {"n": 2})
    assert values == {}
    assert candidate.sql_template.endswith("LIMIT 2")


def test_apply_with_values_raises_when_the_operator_does_not_apply() -> None:
    with pytest.raises(OperatorError, match="does not apply"):
        LimitOperator().apply_with_values(MORE_THAN, {"n": "two"})
    with pytest.raises(OperatorError, match="expected a Candidate"):
        BindOperator().apply_with_values("x", {})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "bound_values",
    [
        (("value2", 1),),
        (("value1", 1), ("value1", 2)),
        (("value1",),),
        [("value1", 1)],
    ],
)
def test_rewrite_rejects_bound_values_that_are_not_its_slots(
    bound_values: object,
) -> None:
    with pytest.raises(OperatorError, match="bound_values"):
        Rewrite(
            sql_template=MORE_THAN.sql_template,
            slots=MORE_THAN.slots,
            value_slots=MORE_THAN.value_slots,
            phrase="",
            bound_values=bound_values,  # type: ignore[arg-type]
        )


def test_rewrite_messages_never_repeat_a_bound_value() -> None:
    with pytest.raises(OperatorError) as raised:
        Rewrite("SELECT 1", (), (), "", bound_values=(("value1", "secret-9183"),))
    assert "secret-9183" not in str(raised.value), "message repeats a value"


def test_registry_returns_the_values_with_the_candidate() -> None:
    registry = OperatorRegistry()
    registry.register(BindOperator())
    candidate, values = registry.apply_with_values_if_applicable(
        "bind", MORE_THAN, {"n": 3}
    )
    assert values == {"value1": 3}
    assert registry.apply_if_applicable("bind", MORE_THAN, {"n": 3}) == candidate


def test_registry_gives_none_when_the_operator_does_not_apply() -> None:
    registry = OperatorRegistry()
    registry.register(BindOperator())
    plain = MORE_THAN.__class__(
        **{**MORE_THAN.__dict__, "slots": (), "value_slots": ()}
        | {"sql_template": 'SELECT "c"."id"\nFROM "s"."c" AS "c"'}
    )
    assert registry.apply_with_values_if_applicable("bind", plain, {}) is None
    with pytest.raises(OperatorError, match="no operator named"):
        registry.apply_with_values_if_applicable("nope", MORE_THAN, {})
