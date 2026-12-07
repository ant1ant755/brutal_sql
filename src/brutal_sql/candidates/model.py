"""The candidate record: one sentence and the SQL it stands for.

A candidate is one entry of the universe the question is matched against. A
plain join candidate is a join tree read from one subject with one attribute
variant; its SQL has no slots and its shape id is empty. An aggregation
candidate is one aggregation shape; its SQL keeps each AGG slot as {aggN}
until the question picks the function (M5).

The record checks itself when it is made: every text field is filled in, the
slots listed are exactly the {aggN} markers in the SQL, and only an
aggregation candidate (one with a shape id) has slots.
"""

import re
from dataclasses import dataclass

from brutal_sql.graph import GraphError
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN

SLOT_NAME = re.compile(r"agg[1-9][0-9]*")
"""The slot names known so far: AGG slots. Value slots come in M5."""


class CandidateError(GraphError):
    """Raised when a candidate record is not valid or cannot be built."""


@dataclass(frozen=True)
class Candidate:
    """One sentence and the SQL template it stands for, with a stable id.

    candidate_id is built from the tree key, the shape id or attribute
    variant, and the subject, e.g. "customer+orders[...]/v2/r:customer".
    shape_id is "" for a plain join candidate. output_columns names the
    SELECT's columns: "table.column" or an alias such as "agg1". Raises
    CandidateError if a field is empty or has the wrong type, a slot is not a
    known slot name, or the slots do not match the {aggN} markers in the SQL.
    """

    candidate_id: str
    sentence: str
    sql_template: str
    slots: tuple[str, ...]
    tree_key: str
    shape_id: str
    output_columns: tuple[str, ...]

    def __post_init__(self) -> None:
        for field in ("candidate_id", "sentence", "sql_template", "tree_key"):
            _require_text(getattr(self, field), field)
        _require_shape_id(self.shape_id, self.tree_key)
        _require_texts(self.output_columns, "output_columns")
        _require_slots(self.slots, self.sql_template, self.shape_id)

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


def _require_slots(slots: object, sql_template: str, shape_id: str) -> None:
    """Raise CandidateError unless slots are exactly the template's {aggN}."""
    if not isinstance(slots, tuple):
        raise CandidateError(f"slots must be a tuple, got {slots!r}")
    unknown = [s for s in slots if not isinstance(s, str) or not SLOT_NAME.fullmatch(s)]
    if unknown:
        raise CandidateError(f"unknown slot(s) {unknown!r}; expected agg1, agg2...")
    if len(set(slots)) != len(slots):
        raise CandidateError(f"slots repeat a slot: {slots!r}")
    markers = set(SLOT_PATTERN.findall(sql_template))
    if markers != set(slots):
        raise CandidateError(
            f"slots {sorted(slots)!r} do not match the SQL's slots {sorted(markers)!r}"
        )
    if slots and not shape_id:
        raise CandidateError(
            "only an aggregation candidate (with a shape_id) has slots"
        )
