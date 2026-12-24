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

With the question, the value must also belong to the slot's column, by the
same rule as a new filter (where_columns.py): the question names the slot's
column near the value ("more than 3 orders" for number of orders, "manager
2" for employee.manager_id), and names no other column nearer. So "orders
with total amount more than 100" never fills "number of complaints greater
than ___", and "employees with salary 50000" never fills an employee key.
"""

import dataclasses

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph, ValueSlot
from brutal_sql.runtime.operator import Rewrite
from brutal_sql.runtime.operators.where_columns import (
    is_unresolved_tie,
    measure_named_after,
    named_elsewhere,
    nearest_mention,
    twin_columns,
    value_span,
)
from brutal_sql.runtime.operators.where_filter import comparisons
from brutal_sql.runtime.operators.where_nouns import (
    FAR,
    counted_noun,
    counted_noun_distance,
    group_frame_gap,
    is_money,
)
from brutal_sql.runtime.value_model import Value
from brutal_sql.sentences import BLANK
from brutal_sql.sentences.roles import readable_name

KEY_SUFFIX = "_id"


def has_open_slot(candidate: Candidate) -> bool:
    """Return True if the candidate has value slots and a blank in its sentence."""
    return bool(candidate.value_slots) and BLANK in candidate.sentence


def bind_open_slot(
    candidate: Candidate,
    value: Value,
    question: str | None = None,
    graph: Graph | None = None,
) -> Rewrite | None:
    """Return the rewrite that binds value to the candidate's open slot.

    Returns None when the candidate has no open slot, more than one value
    slot, a slot the value does not fit (type or comparison), or, with the
    question, when the value does not belong to the slot's column
    (is_named_for_slot).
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
    if question is not None and not is_named_for_slot(slot, value, question, graph):
        return None
    return Rewrite(
        sql_template=candidate.sql_template,
        slots=candidate.slots,
        value_slots=(dataclasses.replace(slot, operators=(operator,)),),
        phrase="",
        sentence=candidate.sentence.replace(BLANK, value.words.text, 1),
        bound_values=((slot.slot_id, bound),),
    )


def is_named_for_slot(
    slot: ValueSlot, value: Value, question: str, graph: Graph | None = None
) -> bool:
    """Return True if the question names the slot's column near the value.

    It must name the slot's column (slot_names) and, with graph, name no
    other column of the value's role nearer to the value. A count slot's
    bare counted noun ("orders") names it only in the forms of
    where_nouns.py, as in named_elsewhere: "more than 3 orders" and, with
    graph, "customers with orders more than 3", not "orders costing more
    than 100". A count slot that ties with another count column of the same
    noun binds only when the question names its group alone; one that ties
    with another measure ("customers with orders over 100 total amount"), or
    gets a money value ("over $100"), never binds.
    """
    is_count = counted_noun(slot.column.column) is not None
    if is_count and is_money(question, value):
        return False
    distance = _slot_distance(slot, value, question, graph)
    if distance >= FAR:
        return False
    if named_elsewhere(graph, {slot.column}, value, question, distance):
        return False
    twins = twin_columns(graph, slot.column)
    if is_count and named_elsewhere(graph, twins, value, question, distance + 1):
        return False
    if is_count and _frame_meets_a_measure(slot, value, question, graph):
        return False
    return not is_unresolved_tie(graph, slot.column, value, question, distance)


def _frame_meets_a_measure(
    slot: ValueSlot, value: Value, question: str, graph: Graph | None
) -> bool:
    """Return True if only "<group> with <noun>" names the count slot and the
    question names another measure after the value: "customers with orders
    over 100 in total amount" is an amount, not a count."""
    words = value_span(value)
    if group_frame_gap(question, graph, slot.column, words) >= FAR:
        return False
    if counted_noun_distance(question, slot.column.column, words) < FAR:
        return False
    twins = twin_columns(graph, slot.column)
    return measure_named_after(graph, twins, value, question)


def _slot_distance(
    slot: ValueSlot, value: Value, question: str, graph: Graph | None
) -> int:
    """Return the gap from the value to the nearest name of the slot's column."""
    words = value_span(value)
    column = slot.column.column
    noun = counted_noun(column)
    names = [name for name in slot_names(slot) if name != noun]
    return min(
        nearest_mention(question, names, words),
        counted_noun_distance(question, column, words),
        group_frame_gap(question, graph, slot.column, words),
    )


def slot_names(slot: ValueSlot) -> tuple[str, ...]:
    """Return the words a question may use to name a value slot's column.

    count_orders gives "number of orders" and "orders"; manager_id gives
    "manager id" and "manager"; every column gives its own words.
    """
    column = slot.column.column
    names = [readable_name(column)]
    counted = counted_noun(column)
    if counted is not None:
        names += [counted, f"number of {counted}"]
    if column.endswith(KEY_SUFFIX) and column != KEY_SUFFIX:
        names.append(readable_name(column.removesuffix(KEY_SUFFIX)))
    if column == "id":
        names.append(readable_name(slot.column.table))
    return tuple(names)
