"""Fill a candidate's slots: AGG functions in the SQL, values as parameters.

A candidate's SQL keeps {aggN} for each AGG function and {opN} {valueN} for
each value slot (ANT-117). fill_candidate gives back runnable SQL and the
parameters to bind:

    fill_candidate(more_than_n_orders, values={"value1": 3})
    -> FilledQuery('... "count_orders" > %(value1)s ...', {"value1": 3})

The functions must be SUM, AVG, MIN or MAX (fill_agg_slots). A value slot of
a candidate allows one operator, which is written in when values does not
name it; any operator must be one the slot allows. The value itself is never
written into the SQL, and no error message repeats it. Run the result with
connection.exec_driver_sql(filled.sql, filled.parameters).
"""

from collections.abc import Mapping

from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.graph import ValueSlot
from brutal_sql.sql import (
    FilledQuery,
    ValueSlotTemplate,
    fill_agg_slots,
    fill_value_slots,
)


def fill_candidate(
    candidate: Candidate,
    functions: Mapping[str, str] | None = None,
    values: Mapping[str, object] | None = None,
) -> FilledQuery:
    """Return the candidate's SQL with its slots filled, values as parameters.

    functions maps each aggN slot to SUM, AVG, MIN or MAX; values maps each
    valueN slot to its value (and may name an allowed opN). Raises
    CandidateError if candidate is not a Candidate or functions or values is
    not a mapping; SqlBuildError (from fill_agg_slots or fill_value_slots) if
    a slot is missing or unknown, a function or operator is not allowed, or
    a value does not have its slot's type. No message repeats a value.
    """
    if not isinstance(candidate, Candidate):
        raise CandidateError(f"not a Candidate: {type(candidate).__name__}")
    functions = _mapping(functions, "functions")
    values = _mapping(values, "values")
    sql = candidate.sql_template
    if functions or any(slot.startswith("agg") for slot in candidate.slots):
        sql = fill_agg_slots(sql, functions)
    template = ValueSlotTemplate(sql, candidate.value_slots)
    return fill_value_slots(template, with_operators(candidate.value_slots, values))


def with_operators(
    value_slots: tuple[ValueSlot, ...], values: Mapping[str, object]
) -> dict[str, object]:
    """Return values plus opN for each slot that allows one operator only.

    An opN that values already names is kept, for fill_value_slots to check.
    """
    entries = dict(values)
    for slot in value_slots:
        if len(slot.operators) == 1:
            entries.setdefault(slot.operator_slot_id, slot.operators[0])
    return entries


def _mapping(value: object, name: str) -> Mapping:
    """Return value, {} for None; raise CandidateError for a non-mapping."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise CandidateError(f"{name} must be a mapping, got a {type(value).__name__}")
    return value
