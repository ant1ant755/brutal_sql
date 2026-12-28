"""The compare-overall operator: compare a column with one overall value (M5.09).

    "orders above the average amount" on
        SELECT "orders"."id", "orders"."total_amount"
        FROM "joins_shop"."orders" AS "orders"
    -> ... WHERE "orders"."total_amount" > (SELECT AVG("overall"."total_amount")
           FROM "joins_shop"."orders" AS "overall")
       phrase "with total amount above average"

The parameters are "hint", a compare_overall Hint (from read_hints, or from
overall_value.extreme_hint for "the highest / lowest"), and optionally
"question", the text it came from. The hint gives:

* comparison and function: one of the allowed pairs of overall_value.py
  (">" or "<" with AVG, "=" with MAX or MIN). A missing function is AVG;
* column (optional): the output column to compare, e.g. "orders.total_amount".

The column must be a plain measure in the candidate's output, chosen by
compare_columns.choose_measure. AVG is over the whole table, whatever the
candidate filters or joins. MAX and MIN are over the whole table too, so
they apply only when the candidate keeps every row of that table
(compare_columns.keeps_every_row); elsewhere ORDER BY / LIMIT answers "the
highest".

It applies to a plain, non-aggregation SELECT with no open value slot.
A column on the nullable side of a LEFT JOIN is not compared: that would
turn the LEFT JOIN into an inner join. A mirror or derived node's column
has no table of its own to compute the overall value from.

On a grouped candidate, "= MAX" and "= MIN" compare a COUNT or AGG output
with its extreme over the candidate's own groups, in HAVING
(compare_grouped.py, ANT-124): "the customer with the most orders".

No value is bound: the comparison and function are allowlisted constants,
and every identifier comes from the graph. applies_to never raises on what
the question gave; a candidate that is not a Candidate, parameters that are
not a mapping, or a "hint" that is not a compare_overall Hint raise
OperatorError.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.compare_columns import (
    CompareRequest,
    choose_measure,
    keeps_every_row,
)
from brutal_sql.runtime.operators.compare_grouped import (
    choose_grouped_item,
    extreme_condition,
)
from brutal_sql.runtime.operators.overall_value import (
    AVERAGE,
    COMPARE_OVERALL,
    HIGHEST,
    allowed_pair,
    comparable_node,
    overall_subquery,
)
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import add_condition, is_plain_select
from brutal_sql.runtime.operators.total_rows import misses_a_total
from brutal_sql.runtime.operators.where import filterable_items
from brutal_sql.runtime.operators.where_binding import has_open_slot


@dataclass(frozen=True)
class CompareOverall:
    """The comparison chosen for one candidate: its column, operator, function."""

    item: OutputItem
    comparison: str
    function: str


class CompareOverallOperator(Operator):
    """Keep the rows whose measure is above, below or at an overall value."""

    name = COMPARE_OVERALL

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the column roles and table names come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the hint finds a measure of the candidate to compare.

        Returns False with no "hint", or when the hint or question is not
        usable. Raises OperatorError as the module docstring says.
        """
        return self.choose(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the SQL with the comparison added, and the phrase.

        Raises OperatorError if the operator does not apply.
        """
        comparison = self.choose(candidate, parameters)
        if comparison is None:
            raise OperatorError(
                f"operator {COMPARE_OVERALL!r} does not apply to "
                f"{candidate.candidate_id!r}"
            )
        sql = candidate.sql_template
        if comparison.item.is_aggregate:
            condition = extreme_condition(sql, comparison.item, comparison.function)
            sql = add_condition(sql, "HAVING", condition)
        else:
            sql = add_condition(sql, "WHERE", self.condition(comparison))
        return Rewrite(
            sql_template=sql,
            slots=candidate.slots,
            value_slots=candidate.value_slots,
            phrase=compare_phrase(comparison),
        )

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> CompareOverall | None:
        """Return the comparison for the candidate, or None if it does not apply."""
        require_operator_input(candidate, parameters)
        request = read_compare_request(parameters)
        if request is None:
            return None
        if candidate.is_aggregation:
            item = choose_grouped_item(self._graph, candidate, request)
        else:
            item = self._choose_plain_measure(candidate, request)
        if item is None:
            return None
        return CompareOverall(item, request.comparison, request.function)

    def _choose_plain_measure(
        self, candidate: Candidate, request: CompareRequest
    ) -> OutputItem | None:
        """Return the plain measure of a non-aggregation candidate to compare.

        None when can_compare refuses the candidate, no measure fits, the
        question asks a total of it the candidate's rows do not already
        give (total_rows.misses_a_total), or MAX / MIN would miss rows the
        candidate drops.
        """
        if not can_compare(candidate):
            return None
        measures = [
            item
            for item in filterable_items(self._graph, candidate)
            if is_plain_measure(item) and comparable_node(self._graph, item)
        ]
        item = choose_measure(self._graph, measures, request)
        if item is None or misses_a_total(
            self._graph, candidate, item, request.question
        ):
            return None
        if request.function != AVERAGE and not keeps_every_row(
            self._graph, candidate, item.column.table
        ):
            return None
        return item

    def condition(self, comparison: CompareOverall) -> str:
        """Return the SQL condition, e.g. "t"."c" > (SELECT AVG(...) ...)."""
        item = comparison.item
        node = comparable_node(self._graph, item)
        if node is None:
            raise OperatorError(f"column {item.name!r} has no table of its own")
        subquery = overall_subquery(
            self._graph, node, item.column.column, comparison.function
        )
        return f"{item.expression} {comparison.comparison} {subquery}"


def can_compare(candidate: Candidate) -> bool:
    """Return True for a plain, non-aggregation SELECT with no open value slot."""
    return (
        is_plain_select(candidate.sql_template)
        and not candidate.is_aggregation
        and not has_open_slot(candidate)
    )


def is_plain_measure(item: OutputItem) -> bool:
    """Return True if item is a measure column, not a COUNT or AGG aggregate."""
    return not item.is_aggregate and item.role is ColumnRole.MEASURE


def read_compare_request(parameters: OperatorParameters) -> CompareRequest | None:
    """Return the checked hint and question, or None if they are not usable.

    Raises OperatorError only if "hint" is there but is not a
    compare_overall Hint: that is a caller's mistake, not the question's.
    """
    hint, question = parameters.get("hint"), parameters.get("question")
    if hint is None:
        return None
    if not isinstance(hint, Hint) or hint.operator != COMPARE_OVERALL:
        raise OperatorError(f"'hint' must be a {COMPARE_OVERALL!r} Hint")
    column = hint.parameters.get("column")
    if question is not None and not isinstance(question, str):
        return None
    if column is not None and not isinstance(column, str):
        return None
    pair = allowed_pair(
        hint.parameters.get("comparison"), hint.parameters.get("function")
    )
    if pair is None:
        return None
    return CompareRequest(hint, pair[0], pair[1], column, question)


def compare_phrase(comparison: CompareOverall) -> str:
    """Return the words the comparison adds to the sentence.

    "with total amount above average", "with total amount below average",
    "with the highest total amount", "with the lowest total amount".
    """
    words = comparison.item.words
    if comparison.function == AVERAGE:
        side = "above" if comparison.comparison == ">" else "below"
        return f"with {words} {side} average"
    extreme = "highest" if comparison.function == HIGHEST else "lowest"
    return f"with the {extreme} {words}"
