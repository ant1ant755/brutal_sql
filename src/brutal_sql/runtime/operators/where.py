"""The WHERE operator: filter a candidate by a value of the question (M5.05).

    "orders with total amount more than 100" on
        SELECT "orders"."id", "orders"."total_amount" FROM ... AS "orders"
    -> SELECT ... WHERE "orders"."total_amount" {op1} {value1}
       phrase "with total amount greater than 100", bound {"value1": 100}

The parameters are "value", a Value of extract_values (M5.04), and
optionally "question", the text it came from, so the column named nearest
to the value wins (where_columns.py). On an aggregation candidate a filter
on a COUNT or AGG column becomes HAVING, which repeats the aggregate
expression because Postgres reads no SELECT alias there.

Each comparison is a value slot (graph/value_slot.py) that allows exactly
one operator, so fill_candidate writes it and only an allowed operator ever
reaches the SQL. The value never does: bound_values gives the parameters to
bind, e.g. fill_candidate(new, values=operator.bound_values(old, params)).

A date range [start, end) gives:  > -> >= end,  >= -> >= start,
< -> < start,  <= -> < end, and no comparison or = -> >= start AND < end.
No error message repeats the question or a value.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph, ValueSlot
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.sql_clauses import add_condition
from brutal_sql.runtime.operators.where_columns import choose_column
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


class WhereOperator(Operator):
    """Add a WHERE (or HAVING) filter on the column a value belongs to."""

    name = "where"

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the column roles come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if parameters hold a value and an output column fits it.

        Returns False when there is no "value" parameter. Raises
        OperatorError if "value" is not a Value or "question" not a string.
        """
        return self.plan(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the filtered SQL, its new value slots and the phrase."""
        where = self._require_plan(candidate, parameters)
        added = tuple(slot.slot_id for slot in where.value_slots)
        return Rewrite(
            sql_template=add_condition(
                candidate.sql_template, where.clause, where.condition
            ),
            slots=candidate.slots + added,
            value_slots=candidate.value_slots + where.value_slots,
            phrase=where.phrase,
        )

    def bound_values(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> dict[str, object]:
        """Return the values to bind for the slots rewrite adds, by slot id.

        Raises OperatorError if the operator does not apply.
        """
        where = self._require_plan(candidate, parameters)
        return {
            slot.slot_id: value for slot, value in zip(where.value_slots, where.values)
        }

    def plan(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> WhereFilter | None:
        """Return the filter for the candidate, or None if no column fits."""
        require_operator_input(candidate, parameters)
        value, question = read_parameters(parameters)
        if value is None:
            return None
        item = choose_column(output_items(self._graph, candidate), value, question)
        if item is None:
            return None
        return build_filter(item, value, next_slot_number(candidate))

    def _require_plan(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> WhereFilter:
        """Return the filter, or raise OperatorError if the operator does not apply."""
        where = self.plan(candidate, parameters)
        if where is None:
            raise OperatorError(
                f"operator 'where' does not apply to {candidate.candidate_id!r}"
            )
        return where


def read_parameters(parameters: OperatorParameters) -> tuple[Value | None, str | None]:
    """Return the "value" and "question" parameters, None when missing.

    Raises OperatorError, naming types only, if they have the wrong type.
    """
    value = parameters.get("value")
    if value is not None and not isinstance(value, Value):
        raise OperatorError(f"'value' must be a Value, got {type(value).__name__}")
    question = parameters.get("question")
    if question is not None and not isinstance(question, str):
        raise OperatorError(
            f"'question' must be a string, got {type(question).__name__}"
        )
    return value, question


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
