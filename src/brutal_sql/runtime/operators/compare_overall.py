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

The column must be a plain measure in the candidate's output: the one the
question names nearest the hint, or the only measure there when the
question names none of them ("average amount" for total_amount). It does
not apply when the question names another measure of the graph nearer the
hint, or when several measures are unnamed.

It applies only to a plain, non-aggregation SELECT with no open value slot.
A column on the nullable side of a LEFT JOIN is not compared: that would
turn the LEFT JOIN into an inner join. A mirror or derived node's column
has no table of its own to compute the overall value from.

No value is bound: the comparison and function are allowlisted constants,
and every identifier comes from the graph. applies_to never raises on what
the question gave; a candidate that is not a Candidate, parameters that are
not a mapping, or a "hint" that is not a compare_overall Hint raise
OperatorError.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph, TableColumn
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.order_columns import nearest_item, words_span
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
from brutal_sql.runtime.operators.where import filterable_items
from brutal_sql.runtime.operators.where_binding import has_open_slot
from brutal_sql.runtime.operators.where_columns import (
    FAR,
    mention_names,
    mention_spans,
    nearest_mention,
)
from brutal_sql.sentences.roles import readable_name


@dataclass(frozen=True)
class CompareRequest:
    """What a compare_overall hint asks for, checked against the allowlist."""

    hint: Hint
    comparison: str
    function: str
    column: str | None
    question: str | None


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
        return Rewrite(
            sql_template=add_condition(
                candidate.sql_template, "WHERE", self.condition(comparison)
            ),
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
        if request is None or not can_compare(candidate):
            return None
        measures = [
            item
            for item in filterable_items(self._graph, candidate)
            if is_plain_measure(item) and comparable_node(self._graph, item)
        ]
        item = choose_measure(self._graph, measures, request)
        if item is None:
            return None
        return CompareOverall(item, request.comparison, request.function)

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


def choose_measure(
    graph: Graph, measures: Sequence[OutputItem], request: CompareRequest
) -> OutputItem | None:
    """Return the measure to compare, or None if none fits.

    The hint's column if given; else the measure named nearest the hint;
    else, for an average only, the only measure, unless the question speaks
    of a count ("number of orders"). None when another graph measure is
    named nearer. The highest or lowest of an unnamed measure is no guess.
    """
    if request.column is not None:
        return next((item for item in measures if item.name == request.column), None)
    words, question = request.hint.words, request.question
    best = nearest_item(measures, words, question, named_only=True)
    distance = FAR
    if best is not None:
        distance = nearest_mention(question, mention_names(best), words_span(words))
    elif len(measures) == 1 and is_unnamed_average(graph, request):
        best = measures[0]
    if best is None or named_nearer(graph, measures, words, question, distance):
        return None
    return best


def is_unnamed_average(graph: Graph, request: CompareRequest) -> bool:
    """Return True for an average whose question names no count of a table."""
    if request.function != AVERAGE:
        return False
    counts = [f"number of {readable_name(node.name)}" for node in graph.nodes]
    return not mention_spans(request.question or "", counts)


def named_nearer(
    graph: Graph,
    measures: Sequence[OutputItem],
    hint_words: Sequence[MatchedWords],
    question: str | None,
    distance: int,
) -> bool:
    """Return True if the question names another graph measure nearer the hint.

    Measures with the same name as one of measures (a mirror's copy) do
    not count. With distance FAR, any mention of another measure counts.
    """
    shown = {item.column for item in measures}
    own = {name for item in measures for name in mention_names(item)}
    span = words_span(hint_words)
    distances = [
        nearest_mention(question, names, span)
        for names in other_measure_names(graph, shown, own)
    ]
    return min(distances, default=FAR) < distance


def other_measure_names(
    graph: Graph, shown: set[TableColumn], own: set[str]
) -> list[tuple[str, ...]]:
    """Return the names of each graph measure not in shown, without own names."""
    found = []
    for node in graph.nodes:
        for attribute in node.attributes:
            column = TableColumn(node.name, attribute.name)
            if attribute.role is not ColumnRole.MEASURE or column in shown:
                continue
            names = {
                readable_name(attribute.readable_name),
                readable_name(attribute.name),
            }
            if names - own:
                found.append(tuple(sorted(names - own)))
    return found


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
