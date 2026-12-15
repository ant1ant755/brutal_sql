"""Fill a candidate's own open value slot with a value (M5.05).

A value-slot candidate (pattern 7 or 16, ANT-117) already compares a column
with {op1} {value1}, and its sentence keeps a blank for the value:

    customer with number of orders greater than ___.

When the question's value fits that slot (same type, and the slot allows
the value's comparison), the WHERE operator binds it there instead of adding
a second filter: the SQL stays the same, the slot is narrowed to that one
operator, the blank in the sentence becomes the value's words, and the value
is bound as a query parameter:

    customer with number of orders greater than 3.   bound {"value1": 3}

A candidate is open while its sentence still has the blank. One whose value
does not fit its open slot is not filtered at all, so no {valueN} is ever
left without a value.
"""

import dataclasses

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operator import Rewrite
from brutal_sql.runtime.operators.where_filter import comparisons
from brutal_sql.runtime.value_model import Value
from brutal_sql.sentences import BLANK


def has_open_slot(candidate: Candidate) -> bool:
    """Return True if the candidate has value slots and a blank in its sentence."""
    return bool(candidate.value_slots) and BLANK in candidate.sentence


def bind_open_slot(candidate: Candidate, value: Value) -> Rewrite | None:
    """Return the rewrite that binds value to the candidate's open slot.

    Returns None when the candidate has no open slot, more than one value
    slot, or a slot the value does not fit (type or comparison).
    """
    if not has_open_slot(candidate) or len(candidate.value_slots) != 1:
        return None
    pairs = comparisons(value)
    slot = candidate.value_slots[0]
    if len(pairs) != 1:
        return None
    operator, bound = pairs[0]
    if operator not in slot.operators or not slot.accepts(bound):
        return None
    return Rewrite(
        sql_template=candidate.sql_template,
        slots=candidate.slots,
        value_slots=(dataclasses.replace(slot, operators=(operator,)),),
        phrase="",
        sentence=candidate.sentence.replace(BLANK, value.words.text, 1),
        bound_values=((slot.slot_id, bound),),
    )
