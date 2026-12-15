"""The filter the WHERE operator adds: slots, values and phrase (M5.05).

    total_amount, 100 with ">"  -> "orders"."total_amount" {op1} {value1}
                                   bound (("value1", 100),)
                                   "with total amount greater than 100"

Each comparison is a value slot (graph/value_slot.py) that allows exactly
one operator, so fill_candidate writes it and only an allowed operator ever
reaches the SQL; the value is only ever bound as a query parameter.

A date range [start, end) gives:  > -> >= end,  >= -> >= start,
< -> < start,  <= -> < end, and no comparison or = -> >= start AND < end.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ValueSlot
from brutal_sql.runtime.operator import Rewrite
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import add_condition
from brutal_sql.runtime.value_model import Value, ValueKind

COMPARISON_WORDS = {
    ">": "greater than",
    ">=": "at least",
    "<": "less than",
    "<=": "at most",
    "=": "equal to",
}
DATE_WORDS = {">": "after", ">=": "from", "<": "before", "<=": "up to", "=": "in"}


@dataclass(frozen=True)
class WhereFilter:
    """The filter the WHERE operator adds: column, clause, slots and values."""

    item: OutputItem
    clause: str
    value_slots: tuple[ValueSlot, ...]
    values: tuple[object, ...]
    phrase: str

    @property
    def condition(self) -> str:
        """Return the SQL condition, e.g. "t"."c" {op1} {value1}."""
        return " AND ".join(
            f"{self.item.expression} {slot.operator_placeholder} "
            f"{slot.value_placeholder}"
            for slot in self.value_slots
        )

    def rewrite(self, candidate: Candidate) -> Rewrite:
        """Return the candidate's SQL with this filter, its slots and values."""
        added = tuple(slot.slot_id for slot in self.value_slots)
        return Rewrite(
            sql_template=add_condition(
                candidate.sql_template, self.clause, self.condition
            ),
            slots=candidate.slots + added,
            value_slots=candidate.value_slots + self.value_slots,
            phrase=self.phrase,
            bound_values=tuple(zip(added, self.values)),
        )


def next_slot_number(candidate: Candidate) -> int:
    """Return the number after the candidate's highest value slot (1 if none)."""
    return max((slot.number for slot in candidate.value_slots), default=0) + 1


def build_filter(item: OutputItem, value: Value, first: int) -> WhereFilter:
    """Return the filter of value on item, its slots numbered from first."""
    pairs = comparisons(value)
    slots = tuple(
        ValueSlot(f"value{first + index}", item.column, value.value_type, (operator,))
        for index, (operator, _) in enumerate(pairs)
    )
    clause = "HAVING" if item.is_aggregate else "WHERE"
    values = tuple(bound for _, bound in pairs)
    return WhereFilter(item, clause, slots, values, phrase(item, value))


def comparisons(value: Value) -> tuple[tuple[str, object], ...]:
    """Return (SQL operator, value to bind) for each comparison of value."""
    if value.kind is not ValueKind.DATE:
        return ((value.comparison or "=", value.value),)
    start, end = value.value.start, value.value.end
    return {
        ">": ((">=", end),),
        ">=": ((">=", start),),
        "<": (("<", start),),
        "<=": (("<", end),),
    }.get(value.comparison, ((">=", start), ("<", end)))


def phrase(item: OutputItem, value: Value) -> str:
    """Return the words the filter adds, e.g. "with total amount greater than 3"."""
    if value.kind is ValueKind.ENUM:
        return f"with {item.words} {value.value}"
    if value.kind is ValueKind.DATE:
        words = DATE_WORDS.get(value.comparison, DATE_WORDS["="])
        return f"on {item.words} {words} {value.words.text}"
    words = COMPARISON_WORDS[value.comparison or "="]
    return f"with {item.words} {words} {value.words.text}"
