"""The ratio operator: divide one aggregate by another (M5.11, pattern 13).

Form 1, part of a whole: "percentage of orders that got a complaint" on
    SELECT COUNT(DISTINCT "orders"."id") AS "count_orders"
    FROM "joins_shop"."orders" AS "orders"
    LEFT JOIN "joins_shop"."complaints" AS "complaints" ON ...
-> SELECT 100.0 * COUNT(DISTINCT "orders"."id") FILTER (WHERE
       "complaints"."id" IS NOT NULL) / NULLIF(COUNT(DISTINCT "orders"."id"),
       0) AS "percentage"
   phrase "percentage of orders with complaints"

Form 2, share per group: "share of total amount by country" on
    SELECT "customer"."country", SUM("orders"."total_amount") AS "agg1" ...
    GROUP BY "customer"."country"
-> SELECT "customer"."country", CAST(SUM("orders"."total_amount") AS numeric)
       / NULLIF(SUM(SUM("orders"."total_amount")) OVER (), 0) AS "ratio" ...
   phrase "share of total amount by country"

The parameters are "hint", a ratio Hint (from read_hints, or from
ratio_sql.percent_hint for a "%"), and "question", the text it came from.
The hint's "percent" (or a "%" in the question) multiplies by 100;
otherwise the result is a fraction. ratio_forms.py says when each form fits.

It works on an aggregation candidate only (an operator cannot turn rows into
an aggregation), with no open {aggN} or {valueN} slot (AGG fill runs first),
no outer WHERE or HAVING (the whole would be narrowed), and no ORDER BY or
FETCH. The ratio column is not a COUNT or AGG column, so no operator
sorts or filters by it. A WHERE after a share would shrink the OVER () total
and make every share 1, so the WHERE operator refuses any candidate whose
SELECT holds a window (sql_clauses.selects_a_window).

No value is bound, and no question text reaches the SQL. applies_to never
raises on what the question gave; a candidate that is not a Candidate,
parameters that are not a mapping, or a "hint" that is not a ratio Hint
raise OperatorError.
"""

from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.compare_columns import FILTER_CLAUSES
from brutal_sql.runtime.operators.ratio_day import group_by_day
from brutal_sql.runtime.operators.ratio_forms import (
    PartOfWhole,
    ShareOfTotal,
    choose_part_of_whole,
    choose_share,
)
from brutal_sql.runtime.operators.ratio_sql import (
    RATIO,
    counted_with_match,
    ratio_alias,
    ratio_expression,
    replace_select_item,
    total_over_groups,
    wants_percent,
)
from brutal_sql.runtime.operators.sql_clauses import has_ordering, is_plain_select
from brutal_sql.sentences.roles import readable_name
from brutal_sql.sql.identifiers import quote_identifier


@dataclass(frozen=True)
class RatioRequest:
    """What a ratio hint asks for: a percentage or a fraction, and its words."""

    hint: Hint
    percent: bool
    question: str


@dataclass(frozen=True)
class Ratio:
    """The ratio chosen for one candidate: its form and percent mode."""

    form: PartOfWhole | ShareOfTotal
    percent: bool


class RatioOperator(Operator):
    """Replace a count or sum with its ratio to a whole or to all groups."""

    name = RATIO

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the table keys, joins and names come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the hint finds a ratio the candidate can give.

        Returns False with no "hint", or when the hint or question is not
        usable. Raises OperatorError as the module docstring says.
        """
        return self.choose(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the SQL with the ratio column, its name and the phrase.

        Raises OperatorError if the operator does not apply.
        """
        ratio = self.choose(candidate, parameters)
        if ratio is None:
            raise OperatorError(
                f"operator {RATIO!r} does not apply to {candidate.candidate_id!r}"
            )
        alias = ratio_alias(ratio.percent)
        item = f"{ratio_item(ratio)} AS {quote_identifier(alias)}"
        columns = list(candidate.output_columns)
        columns[ratio.form.index] = alias
        sql = replace_select_item(candidate.sql_template, ratio.form.index, item)
        if isinstance(ratio.form, ShareOfTotal) and ratio.form.by_day:
            sql = group_by_day(sql, ratio.form.group)
        return Rewrite(
            sql_template=sql,
            slots=candidate.slots,
            value_slots=candidate.value_slots,
            phrase=ratio_phrase(ratio),
            output_columns=tuple(columns),
        )

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> Ratio | None:
        """Return the ratio for the candidate, or None if it does not apply."""
        require_operator_input(candidate, parameters)
        request = read_ratio_request(parameters)
        if request is None or not can_take_ratio(candidate):
            return None
        hint, question = request.hint, request.question
        form = choose_part_of_whole(
            self._graph, candidate, hint, question
        ) or choose_share(self._graph, candidate, hint, question)
        return None if form is None else Ratio(form, request.percent)


def can_take_ratio(candidate: Candidate) -> bool:
    """Return True for a plain aggregation with no open slot, filter or order."""
    sql = candidate.sql_template
    return (
        candidate.is_aggregation
        and is_plain_select(sql)
        and not candidate.slots
        and not has_ordering(sql)
        and not any(line.startswith(FILTER_CLAUSES) for line in sql.split("\n"))
    )


def read_ratio_request(parameters: OperatorParameters) -> RatioRequest | None:
    """Return the checked hint, percent mode and question, or None.

    Raises OperatorError only if "hint" is there but is not a ratio Hint:
    that is a caller's mistake, not the question's.
    """
    hint, question = parameters.get("hint"), parameters.get("question")
    if hint is None:
        return None
    if not isinstance(hint, Hint) or hint.operator != RATIO:
        raise OperatorError(f"'hint' must be a {RATIO!r} Hint")
    if not isinstance(question, str) or not has_positions(hint):
        return None
    percent = wants_percent(hint, question)
    if percent is None:
        return None
    return RatioRequest(hint, percent, question)


def has_positions(hint: Hint) -> bool:
    """Return True if the hint's words are MatchedWords, as read_hints gives."""
    words = hint.words
    return isinstance(words, tuple) and all(
        isinstance(matched, MatchedWords) for matched in words
    )


def ratio_item(ratio: Ratio) -> str:
    """Return the SQL expression of the ratio, without its alias."""
    form = ratio.form
    if isinstance(form, PartOfWhole):
        count = form.count.expression
        numerator = counted_with_match(count, form.part_table, form.part_key)
        return ratio_expression(numerator, count, ratio.percent)
    measure = form.measure.expression
    return ratio_expression(measure, total_over_groups(measure), ratio.percent)


def ratio_phrase(ratio: Ratio) -> str:
    """Return the words the ratio adds to the sentence.

    "percentage of orders with complaints", "share of total amount by
    country". The words come from the graph, never from the question.
    """
    kind = "percentage" if ratio.percent else "share"
    form = ratio.form
    if isinstance(form, PartOfWhole):
        whole = readable_name(form.count.column.table)
        return f"{kind} of {whole} with {readable_name(form.part_table)}"
    return f"{kind} of {form.measure.words} by {form.group.words}"
