"""The compare-group operator: compare a row with a value of its own group (M5.10).

Form 1, a measure against its group's average ("orders with total amount
above average per customer"): the candidate is wrapped with
AVG(...) OVER (PARTITION BY ...) and its rows are kept by the comparison
(group_value.average_within_groups). Phrase "with total amount above
average per customer".

Form 2, a column against the same column of a joined alias ("employee with
salary greater than managers salary"): one WHERE line
"employee"."salary" > "managers"."salary" (group_columns.py). Phrase
"with salary greater than managers salary".

The parameters are "hint", a compare_group Hint, and optionally "question".
A hint with function AVG and a partition (read_hints: "above average per
customer") is form 1; a hint with a comparison only (group_value.column_hint
of a WHERE hint) is form 2. Anything else does not apply.

Form 1 applies only where the window's average is the true per-group
average over the measure's table: the candidate's rows must be exactly the
rows of that table (rows_match_table, which reads the candidate's own JOIN
lines so a join that repeats rows is refused), with no ordering, and groups
of more than one row. Both forms apply only to non-aggregation candidates with no
open value slot; a column on the nullable side of a LEFT JOIN is never used.

No value is bound: comparisons and the function are allowlisted constants,
and every identifier comes from the graph or the candidate's own SELECT.
applies_to never raises on what the question gave; a candidate that is not
a Candidate, parameters that are not a mapping, or a "hint" that is not a
compare_group Hint raise OperatorError.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.compare_group_rules import (
    GroupAverage,
    GroupCompareRequest,
    choose_group_average,
)
from brutal_sql.runtime.operators.compare_overall import can_compare
from brutal_sql.runtime.operators.group_columns import ColumnPair, choose_column_pair
from brutal_sql.runtime.operators.group_value import (
    COMPARE_GROUP,
    GROUP_COLUMN,
    average_within_groups,
    column_comparison,
    group_average_pair,
)
from brutal_sql.runtime.operators.order_columns import words_span
from brutal_sql.runtime.operators.sql_clauses import add_condition
from brutal_sql.runtime.operators.where import filterable_items

COMPARISON_WORDS = {
    ">": "greater than",
    ">=": "at least",
    "<": "less than",
    "<=": "at most",
    "=": "equal to",
}


@dataclass(frozen=True)
class ColumnComparison:
    """Form 2 chosen for one candidate: its column pair and comparison."""

    pair: ColumnPair
    comparison: str


class CompareGroupOperator(Operator):
    """Keep the rows whose value is above or below a value of their group."""

    name = COMPARE_GROUP

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the column roles and table names come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the hint finds what to compare in the candidate.

        Returns False with no "hint", or when the hint or question is not
        usable. Raises OperatorError as the module docstring says.
        """
        return self.choose(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the SQL with the comparison added, and the phrase.

        Raises OperatorError if the operator does not apply.
        """
        chosen = self.choose(candidate, parameters)
        if chosen is None:
            raise OperatorError(
                f"operator {COMPARE_GROUP!r} does not apply to "
                f"{candidate.candidate_id!r}"
            )
        if isinstance(chosen, ColumnComparison):
            return _column_rewrite(candidate, chosen)
        return _group_rewrite(candidate, chosen)

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> GroupAverage | ColumnComparison | None:
        """Return form 1 or form 2 for the candidate, or None if neither applies."""
        require_operator_input(candidate, parameters)
        request = read_group_compare_request(parameters)
        if request is None or not can_compare(candidate):
            return None
        if request.function is not None:
            return choose_group_average(self._graph, candidate, request)
        items = filterable_items(self._graph, candidate)
        span = words_span(request.hint.words)
        pair = choose_column_pair(self._graph, items, span, request.question)
        return None if pair is None else ColumnComparison(pair, request.comparison)


def _group_rewrite(candidate: Candidate, chosen: GroupAverage) -> Rewrite:
    """Return form 1's rewrite: the candidate wrapped with its group average."""
    measure = (chosen.item.expression, chosen.item.column.column)
    sql = average_within_groups(
        candidate.sql_template,
        measure,
        chosen.partition.item.expression,
        chosen.comparison,
    )
    side = "above" if chosen.comparison == ">" else "below"
    phrase = f"with {chosen.item.words} {side} average per {chosen.partition.words}"
    return Rewrite(
        sql_template=sql,
        slots=candidate.slots,
        value_slots=candidate.value_slots,
        phrase=phrase,
        output_columns=candidate.output_columns + (GROUP_COLUMN,),
    )


def _column_rewrite(candidate: Candidate, chosen: ColumnComparison) -> Rewrite:
    """Return form 2's rewrite: one WHERE line comparing the two columns."""
    pair = chosen.pair
    condition = f"{pair.left.expression} {chosen.comparison} {pair.right.expression}"
    words = COMPARISON_WORDS[chosen.comparison]
    phrase = f"with {pair.left.words} {words} {pair.right_table} {pair.right.words}"
    return Rewrite(
        sql_template=add_condition(candidate.sql_template, "WHERE", condition),
        slots=candidate.slots,
        value_slots=candidate.value_slots,
        phrase=phrase,
    )


def read_group_compare_request(
    parameters: OperatorParameters,
) -> GroupCompareRequest | None:
    """Return the checked hint and question, or None if they are not usable.

    Raises OperatorError only if "hint" is there but is not a compare_group
    Hint: that is a caller's mistake, not the question's.
    """
    hint, question = parameters.get("hint"), parameters.get("question")
    if hint is None:
        return None
    if not isinstance(hint, Hint) or hint.operator != COMPARE_GROUP:
        raise OperatorError(f"'hint' must be a {COMPARE_GROUP!r} Hint")
    if question is not None and not isinstance(question, str):
        return None
    return _checked_request(hint, question)


def _checked_request(hint: Hint, question: str | None) -> GroupCompareRequest | None:
    """Return the request of hint if its parameters are allowed, else None.

    Form 2 (no function) takes a comparison of COLUMN_COMPARISONS and no
    partition; form 1 takes "> AVG" or "< AVG", a non-blank partition and
    an optional column name.
    """
    comparison = hint.parameters.get("comparison")
    function = hint.parameters.get("function")
    partition = hint.parameters.get("partition")
    if function is None:
        checked = column_comparison(comparison)
        if checked is None or partition is not None:
            return None
        return GroupCompareRequest(hint, checked, None, None, question)
    pair = group_average_pair(comparison, function)
    column = hint.parameters.get("column")
    if pair is None or not isinstance(partition, str) or not partition.strip():
        return None
    if column is not None and not isinstance(column, str):
        return None
    return GroupCompareRequest(hint, *pair, partition, question, column)
