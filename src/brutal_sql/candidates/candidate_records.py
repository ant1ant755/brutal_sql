"""One candidate as a plain JSON record of a candidate file, and back.

A record holds CANDIDATE_KEYS, tuples as lists. Only a candidate with value
slots also has a "value_slots" list (ANT-117), so every other line reads as
before:

    "value_slots": [{"slot_id": "value1", "table": "orders_by_customer",
                     "column": "count_orders", "value_type": "number",
                     "operators": [">"]}]
"""

from typing import Any

from brutal_sql.candidates.model import Candidate, CandidateError
from brutal_sql.graph import GraphError, TableColumn, ValueSlot, ValueType

CANDIDATE_KEYS = (
    "candidate_id",
    "sentence",
    "sql_template",
    "slots",
    "tree_key",
    "shape_id",
    "output_columns",
)
LIST_KEYS = frozenset(("slots", "output_columns"))

VALUE_SLOT_KEYS = ("slot_id", "table", "column", "value_type", "operators")


def candidate_to_record(candidate: object) -> dict[str, Any]:
    """Return one candidate as a plain dict, its tuples as lists."""
    if not isinstance(candidate, Candidate):
        raise CandidateError(f"not a Candidate: {candidate!r}")
    record = {key: getattr(candidate, key) for key in CANDIDATE_KEYS}
    for key in LIST_KEYS:
        record[key] = list(record[key])
    if candidate.value_slots:
        record["value_slots"] = value_slots_to_records(candidate.value_slots)
    return record


def candidate_from_record(record: dict[str, Any], number: int) -> Candidate:
    """Rebuild one candidate; Candidate checks its fields."""
    if set(record) - {"value_slots"} != set(CANDIDATE_KEYS):
        raise CandidateError(
            f"line {number} must have exactly {list(CANDIDATE_KEYS)}, "
            f"got {sorted(record)}"
        )
    values = dict(record)
    for key in LIST_KEYS:
        if not isinstance(values[key], list):
            raise CandidateError(f"line {number}: {key} must be a list")
        values[key] = tuple(values[key])
    try:
        if "value_slots" in values:
            values["value_slots"] = value_slots_from_records(values["value_slots"])
        return Candidate(**values)
    except CandidateError as error:
        raise CandidateError(f"line {number}: {error}") from error


def value_slots_to_records(value_slots: tuple[ValueSlot, ...]) -> list[dict]:
    """Return each value slot as a dict of strings and a list of operators."""
    return [
        {
            "slot_id": slot.slot_id,
            "table": slot.column.table,
            "column": slot.column.column,
            "value_type": str(slot.value_type),
            "operators": list(slot.operators),
        }
        for slot in value_slots
    ]


def value_slots_from_records(records: object) -> tuple[ValueSlot, ...]:
    """Rebuild the value slots of value_slots_to_records output.

    Raises CandidateError if records is not a list of dicts with exactly
    VALUE_SLOT_KEYS, or a slot is not valid (ValueSlot's own checks).
    """
    if not isinstance(records, list):
        raise CandidateError("value_slots must be a list")
    return tuple(_value_slot_from_record(record) for record in records)


def _value_slot_from_record(record: Any) -> ValueSlot:
    """Rebuild one ValueSlot from its record."""
    if not isinstance(record, dict) or set(record) != set(VALUE_SLOT_KEYS):
        raise CandidateError(f"a value slot must have exactly {list(VALUE_SLOT_KEYS)}")
    try:
        return ValueSlot(
            record["slot_id"],
            TableColumn(record["table"], record["column"]),
            ValueType(record["value_type"]),
            tuple(record["operators"]) if isinstance(record["operators"], list) else (),
        )
    except (GraphError, ValueError, TypeError) as error:
        raise CandidateError(f"invalid value slot: {error}") from error
