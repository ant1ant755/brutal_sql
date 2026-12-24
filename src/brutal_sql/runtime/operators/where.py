"""The WHERE operator: filter a candidate by a value of the question (M5.05).

    "orders with total amount more than 100" on
        SELECT "orders"."id", "orders"."total_amount" FROM ... AS "orders"
    -> SELECT ... WHERE "orders"."total_amount" {op1} {value1}
       phrase "with total amount greater than 100", bound {"value1": 100}

The parameters are "value", a Value of extract_values (M5.04), and
optionally "question", the text it came from, so the column named nearest
to the value wins (where_columns.py). On an aggregation candidate a filter
on a COUNT or AGG column becomes HAVING, which repeats the aggregate
expression because Postgres reads no SELECT alias there. A column on the
nullable side of a LEFT JOIN is never filtered: that would turn the LEFT
JOIN into the inner join another candidate already has.

A candidate whose SELECT holds a window (a ratio's share over all groups,
M5.11) is never filtered: the window is computed after WHERE and HAVING, so
a filter would change it (every share would become 1).

A value-slot candidate whose value is still a blank gets the value bound to
its own slot instead (where_binding.py). A value with an unclear negation
("not much over 7", "not after March 2024",
value_negations.is_unclear_comparison) filters nothing.

A chosen column is still not filtered when where_guards.may_filter says
no (ANT-126): an aggregate of a candidate with no GROUP BY ("7 orders"
is never HAVING COUNT(*) = 7 over the whole table), a grouped COUNT whose
group the question does not name, or a year after a bare word on a column
the question does not name ("orders over 2024").

The values to bind travel with the rewrite (Rewrite.bound_values), so
apply_with_values returns the new candidate and its values together:

    filtered, values = operator.apply_with_values(candidate, parameters)
    fill_candidate(filtered, values=values)

No value is ever written into the SQL, and no error message repeats the
question or a value.
"""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.sql_clauses import (
    left_joined_tables,
    selects_a_window,
)
from brutal_sql.runtime.operators.where_binding import bind_open_slot, has_open_slot
from brutal_sql.runtime.operators.where_columns import choose_column
from brutal_sql.runtime.operators.where_filter import build_filter, next_slot_number
from brutal_sql.runtime.operators.where_guards import may_filter
from brutal_sql.runtime.value_model import Value
from brutal_sql.runtime.value_negations import is_unclear_comparison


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
        """Return True if parameters hold a value that fits the candidate.

        Returns False when there is no "value" parameter. Raises
        OperatorError if "value" is not a Value or "question" not a string.
        """
        return self._rewrite_or_none(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the filtered SQL, its value slots, phrase and bound values.

        Raises OperatorError if the operator does not apply.
        """
        rewrite = self._rewrite_or_none(candidate, parameters)
        if rewrite is None:
            raise OperatorError(
                f"operator 'where' does not apply to {candidate.candidate_id!r}"
            )
        return rewrite

    def _rewrite_or_none(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> Rewrite | None:
        """Return the rewrite for the candidate, or None if it does not apply."""
        require_operator_input(candidate, parameters)
        value, question = read_parameters(parameters)
        if value is None or selects_a_window(candidate.sql_template):
            return None
        if question is not None and is_unclear_comparison(question, value, self._graph):
            return None
        if has_open_slot(candidate):
            return bind_open_slot(candidate, value, question, self._graph)
        items = filterable_items(self._graph, candidate)
        item = choose_column(items, value, question, self._graph)
        if item is None or not may_filter(candidate, item, items, value, question):
            return None
        return build_filter(item, value, next_slot_number(candidate)).rewrite(candidate)


def filterable_items(graph: Graph, candidate: Candidate) -> tuple[OutputItem, ...]:
    """Return the output columns a filter may use.

    A column of a table on the nullable side of a LEFT JOIN is left out; an
    aggregate over it is kept, since HAVING does not drop the outer rows.
    """
    nullable = left_joined_tables(candidate.sql_template)
    return tuple(
        item
        for item in output_items(graph, candidate)
        if item.is_aggregate or item.column.table not in nullable
    )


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
