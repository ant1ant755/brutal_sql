"""The candidate record: one sentence and the SQL it stands for.

A candidate is one entry of the universe the question is matched against. A
plain join candidate is a join tree read from one subject with one attribute
variant; its shape id is empty. An aggregation candidate is one aggregation
shape. Their SQL keeps each AGG slot as {aggN} until the question picks the
function (M5); a plain candidate has AGG slots only from a derived node's
summary (ANT-117).

A value-slot candidate (pattern 7 or 16, ANT-117) also holds value slots:
its SQL compares a column with {opN} {valueN}, and value_slots says which
column, value type and operator each one takes. The value is always sent as
a bound parameter (candidates/filling.py).

The record checks itself when it is made: every text field is filled in,
slots lists exactly the {aggN} markers and the value slot ids of the SQL,
and the value slots match the SQL's {opN}/{valueN} markers.
"""

import re
from dataclasses import dataclass

from brutal_sql.graph import GraphError, ValueSlot
from brutal_sql.sql import SqlBuildError, ValueSlotTemplate
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN

SLOT_NAME = re.compile(r"(?:agg|value)[1-9][0-9]*")
"""The slot names: AGG slots (agg1, ...) and value slots (value1, ...)."""


class CandidateError(GraphError):
    """Raised when a candidate record is not valid or cannot be built."""


@dataclass(frozen=True)
class Candidate:
    """One sentence and the SQL template it stands for, with a stable id.

    candidate_id is built from the tree key, the shape id or attribute
    variant, and the subject, e.g. "customer+orders[...]/v2/r:customer".
    shape_id is "" for a plain join candidate. output_columns names the
    SELECT's columns: "table.column" or an alias such as "agg1".
    value_slots holds the ValueSlot of each valueN in slots, in order.
    Raises CandidateError if a field is empty or has the wrong type, a slot
    is not a known slot name, or the slots do not match the SQL's markers.
    """

    candidate_id: str
    sentence: str
    sql_template: str
    slots: tuple[str, ...]
    tree_key: str
    shape_id: str
    output_columns: tuple[str, ...]
    value_slots: tuple[ValueSlot, ...] = ()

    def __post_init__(self) -> None:
        for field in ("candidate_id", "sentence", "sql_template", "tree_key"):
            _require_text(getattr(self, field), field)
        _require_shape_id(self.shape_id, self.tree_key)
        _require_texts(self.output_columns, "output_columns")
        _require_slots(self.slots, self.sql_template)
        _require_value_slots(self.value_slots, self.slots, self.sql_template)

    @property
    def is_aggregation(self) -> bool:
        """True for an aggregation candidate (one built from a shape)."""
        return bool(self.shape_id)


def _require_text(value: object, field: str) -> None:
    """Raise CandidateError unless value is a string with words in it."""
    if not isinstance(value, str) or not value.strip():
        raise CandidateError(f"{field} must be a non-empty string, got {value!r}")


def _require_texts(values: object, field: str) -> None:
    """Raise CandidateError unless values is a non-empty tuple of filled strings."""
    if not isinstance(values, tuple) or not values:
        raise CandidateError(f"{field} must be a non-empty tuple, got {values!r}")
    for value in values:
        _require_text(value, field)


def _require_shape_id(shape_id: object, tree_key: str) -> None:
    """Raise CandidateError unless shape_id is "" or starts with tree_key + "/"."""
    if not isinstance(shape_id, str):
        raise CandidateError(f"shape_id must be a string, got {shape_id!r}")
    if shape_id and not shape_id.startswith(tree_key + "/"):
        raise CandidateError(
            f"shape_id {shape_id!r} does not belong to tree key {tree_key!r}"
        )


def _require_slots(slots: object, sql_template: str) -> None:
    """Raise CandidateError unless slots are the template's {aggN} and valueN."""
    if not isinstance(slots, tuple):
        raise CandidateError(f"slots must be a tuple, got {slots!r}")
    unknown = [s for s in slots if not isinstance(s, str) or not SLOT_NAME.fullmatch(s)]
    if unknown:
        raise CandidateError(
            f"unknown slot(s) {unknown!r}; expected agg1, agg2... or value1..."
        )
    if len(set(slots)) != len(slots):
        raise CandidateError(f"slots repeat a slot: {slots!r}")
    markers = set(SLOT_PATTERN.findall(sql_template))
    listed = {slot for slot in slots if slot.startswith("agg")}
    if markers != listed:
        raise CandidateError(
            f"slots {sorted(listed)!r} do not match the SQL's slots {sorted(markers)!r}"
        )


def _require_value_slots(value_slots: object, slots: tuple, sql_template: str) -> None:
    """Raise CandidateError unless value_slots are the valueN of slots and SQL."""
    if not isinstance(value_slots, tuple):
        raise CandidateError(f"value_slots must be a tuple, got {value_slots!r}")
    try:
        ValueSlotTemplate(sql_template, value_slots)
    except SqlBuildError as error:
        raise CandidateError(f"value_slots: {error}") from error
    named = [slot.slot_id for slot in value_slots]
    listed = [slot for slot in slots if slot.startswith("value")]
    if named != listed:
        raise CandidateError(
            f"value slots {named!r} do not match the value slots listed {listed!r}"
        )
