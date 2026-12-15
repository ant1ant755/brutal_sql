"""The operator registry: runtime operators by name.

The pipeline looks operators up by the name a hint gives (M5.02) and applies
them only to candidates they apply to. There is no global registry: each
caller builds its own, so tests never share state.
"""

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    require_operator_input,
    require_operator_name,
)


class OperatorRegistry:
    """Runtime operators by name, in the order they were registered."""

    def __init__(self) -> None:
        self._operators: dict[str, Operator] = {}

    def register(self, operator: Operator) -> None:
        """Add an operator under its name.

        Raises OperatorError if it is not an Operator, its name is not
        lowercase words joined by "_", or the name is already registered.
        """
        if not isinstance(operator, Operator):
            raise OperatorError(f"expected an Operator, got {operator!r}")
        name = operator.name
        require_operator_name(name)
        if name in self._operators:
            raise OperatorError(f"an operator named {name!r} is already registered")
        self._operators[name] = operator

    def get(self, name: str) -> Operator:
        """Return the operator with this name; raise OperatorError if unknown."""
        operator = self._operators.get(name)
        if operator is None:
            raise OperatorError(
                f"no operator named {name!r}; known: {sorted(self._operators)!r}"
            )
        return operator

    def names(self) -> tuple[str, ...]:
        """Return the registered names, in the order they were registered."""
        return tuple(self._operators)

    def applicable(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> tuple[Operator, ...]:
        """Return the registered operators that apply to the candidate.

        Raises OperatorError if candidate is not a Candidate or parameters
        is not a mapping.
        """
        require_operator_input(candidate, parameters)
        return tuple(
            operator
            for operator in self._operators.values()
            if operator.applies_to(candidate, parameters)
        )

    def apply_if_applicable(
        self, name: str, candidate: Candidate, parameters: OperatorParameters
    ) -> Candidate | None:
        """Apply the named operator to the candidate if it applies to it.

        Returns the new candidate, or None when the operator does not apply
        (it is then never run). Raises OperatorError for an unknown name, a
        candidate that is not a Candidate or parameters that are not a map.
        """
        found = self.apply_with_values_if_applicable(name, candidate, parameters)
        return None if found is None else found[0]

    def apply_with_values_if_applicable(
        self, name: str, candidate: Candidate, parameters: OperatorParameters
    ) -> tuple[Candidate, dict[str, object]] | None:
        """Apply the named operator, returning the candidate and bound values.

        The values are those of the operator's rewrite (apply_with_values),
        e.g. {"value1": 3}. Returns None when the operator does not apply.
        Raises OperatorError as apply_if_applicable does.
        """
        require_operator_input(candidate, parameters)
        operator = self.get(name)
        if not operator.applies_to(candidate, parameters):
            return None
        rewrite = operator._checked_rewrite(candidate, parameters)
        return operator._build(candidate, rewrite), dict(rewrite.bound_values)
