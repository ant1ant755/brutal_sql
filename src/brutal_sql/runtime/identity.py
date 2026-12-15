"""The identity operator: changes nothing but the id (for tests)."""

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operator import Operator, OperatorParameters, Rewrite


class IdentityOperator(Operator):
    """An operator that applies to every candidate and keeps it as it is.

    The result equals the input except for its id, "<old id>+identity".
    """

    name = "identity"

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True: identity works on every candidate."""
        return True

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the candidate's own SQL, slots and value slots, and no phrase."""
        return Rewrite(
            sql_template=candidate.sql_template,
            slots=candidate.slots,
            value_slots=candidate.value_slots,
            phrase="",
        )
