"""compare_overall on a grouped candidate: a COUNT or AGG at its MAX / MIN (ANT-124).

    "the customer with the most orders" on
        SELECT "customer"."name", COUNT(DISTINCT "orders"."id") AS "count_orders"
        FROM "joins_shop"."customer" AS "customer"
        JOIN "joins_shop"."orders" AS "orders" ON ...
        GROUP BY "customer"."name"
    -> ... HAVING COUNT(DISTINCT "orders"."id") = (SELECT
           MAX("extreme"."count_orders") FROM (SELECT ... GROUP BY
           "customer"."name") AS "extreme")                     <- one line
       phrase "with the highest number of orders"

The extreme is taken over the candidate's own groups: the scalar subquery
is the candidate itself, on one line, with any semi- or anti-join WHERE it
already has, so the comparison is "= MAX" among the rows it lists. Every
group equal to the extreme is kept, so ties are never dropped. The output
columns stay the same.

It applies only to MAX or MIN (AVG of a grouped output is refused), and
only to an aggregation candidate with a GROUP BY, written as a plain SELECT
with no ORDER BY / FETCH, no window in its SELECT, no open {aggN} slot and
no value slot: a filtered version ("from UK with the most orders") is left
to ORDER BY + LIMIT, since a {valueN} marker may appear only once. The
column is the COUNT or AGG output the question names
(order_columns.named_aggregate, as for ORDER BY + LIMIT), or the hint's
column. It does not apply to date wording ("the earliest order") or to a
"per X" question, which asks for a row per group. grouped_rows.py says when
fan-out or missing groups make the extreme wrong. A COUNT's extreme is taken
only over a candidate that holds every group, with 0 rows too (a LEFT
JOIN): on an inner-join count "the fewest" would miss the groups with no
rows, so inner counts, for MAX too, are left to ORDER BY + LIMIT. A
lowest SUM is refused the same way (total_rows.lowest_total_fits, ANT-134).

Every identifier comes from the candidate's own SQL; the function is an
allowlisted constant and no value is bound.
"""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import Graph
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.agg_fill import ranks_rows
from brutal_sql.runtime.operators.compare_columns import CompareRequest
from brutal_sql.runtime.operators.each_words import each_phrases
from brutal_sql.runtime.operators.grouped_rows import (
    counts_rows_once,
    keeps_empty_groups,
)
from brutal_sql.runtime.operators.order_columns import (
    is_date_wording,
    named_aggregate,
)
from brutal_sql.runtime.operators.overall_value import HIGHEST, LOWEST
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.sql_clauses import (
    has_ordering,
    is_plain_select,
    selects_a_window,
)
from brutal_sql.runtime.operators.total_rows import lowest_total_fits
from brutal_sql.sql.identifiers import quote_identifier

EXTREME_FUNCTIONS = (HIGHEST, LOWEST)
EXTREME_ALIAS = "extreme"


def can_compare_grouped(candidate: Candidate) -> bool:
    """Return True for a grouped aggregation SELECT the extreme can filter.

    It has a GROUP BY, one clause per line, no ordering, no window in its
    SELECT, no value slot (open or bound) and no open {aggN} slot. A bound
    value is refused too: the subquery repeats the candidate's SQL, and a
    candidate's {valueN} marker may appear only once.
    """
    sql = candidate.sql_template
    return (
        candidate.is_aggregation
        and is_plain_select(sql)
        and ranks_rows(candidate)
        and not has_ordering(sql)
        and not selects_a_window(sql)
        and not candidate.value_slots
        and not any(slot.startswith("agg") for slot in candidate.slots)
    )


def choose_grouped_item(
    graph: Graph, candidate: Candidate, request: CompareRequest
) -> OutputItem | None:
    """Return the COUNT or AGG output to compare with its MAX / MIN, or None.

    None for AVG, a candidate can_compare_grouped refuses, date wording, a
    "per X" question, no named aggregate, an aggregate repeated rows would
    change, a COUNT over a candidate that has lost its empty groups, or
    a lowest SUM that may miss a group with no rows (total_rows.py).
    """
    if request.function not in EXTREME_FUNCTIONS:
        return None
    if not can_compare_grouped(candidate) or asks_each_group(request):
        return None
    item = requested_aggregate(graph, candidate, request)
    if item is None or not counts_rows_once(graph, candidate, item):
        return None
    if request.function == LOWEST and not lowest_total_fits(graph, candidate, item):
        return None
    if item.expression.startswith("COUNT("):
        return item if keeps_empty_groups(graph, candidate, item) else None
    return item


def asks_each_group(request: CompareRequest) -> bool:
    """Return True for date wording or a "per X" phrase in the question."""
    if is_date_wording(request.hint.words):
        return True
    return request.question is not None and bool(each_phrases(request.question))


def requested_aggregate(
    graph: Graph, candidate: Candidate, request: CompareRequest
) -> OutputItem | None:
    """Return the hint's aggregate column, else the one the question names."""
    items = output_items(graph, candidate)
    if request.column is not None:
        return next(
            (
                item
                for item in items
                if item.is_aggregate and item.name == request.column
            ),
            None,
        )
    return named_aggregate(graph, items, request.hint.words, request.question)


def extreme_condition(sql: str, item: OutputItem, function: str) -> str:
    """Return the HAVING condition: item's aggregate = its MAX / MIN over sql.

    Raises OperatorError if function is not MAX or MIN, item is not an
    aggregate, or sql is not a plain SELECT.
    """
    if type(function) is not str or function not in EXTREME_FUNCTIONS:
        raise OperatorError(f"function must be one of {EXTREME_FUNCTIONS}")
    if not isinstance(item, OutputItem) or not item.is_aggregate:
        raise OperatorError("item must be a COUNT or AGG output column")
    if not is_plain_select(sql):
        raise OperatorError("only a plain SELECT can be compared with its extreme")
    # Write the allowlist's own constant, never the caller's string object.
    written = EXTREME_FUNCTIONS[EXTREME_FUNCTIONS.index(function)]
    alias = quote_identifier(EXTREME_ALIAS)
    inner = " ".join(sql.split("\n"))
    column = f"{alias}.{quote_identifier(item.name)}"
    subquery = f"(SELECT {written}({column}) FROM ({inner}) AS {alias})"
    return f"{item.expression} = {subquery}"
