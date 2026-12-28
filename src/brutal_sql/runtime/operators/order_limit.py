"""The ORDER BY and LIMIT operator: keep the first N rows overall (M5.07).

    "latest 2 orders" on
        SELECT "orders"."id", "orders"."customer_id", "orders"."ordered_at"
        FROM "joins_shop"."orders" AS "orders"
    -> ... ORDER BY "orders"."ordered_at" DESC NULLS LAST
           FETCH FIRST 2 ROWS WITH TIES
       phrase "latest 2 by ordered at"

The parameters are "hint", an order_limit Hint (from read_hints, or one of
AggFillVersion.order_hints), and optionally "question", the text it came
from. The hint gives:

* direction: "ASC" or "DESC", nothing else;
* n: how many rows to keep, a whole number of at least 1 (1 when missing,
  e.g. "the most", "latest"). It is written as a checked int literal, not a
  bound parameter. An n too large for SQL (above BIGINT_MAX) means the
  operator does not apply; n below 1 or not an int raises;
* sort_column (optional): the output column to sort by, e.g. "agg1".

The sort column is chosen by order_columns.choose_sort_item. FETCH FIRST n
ROWS WITH TIES keeps every row equal to the n-th, so "the customer with the
most orders" lists all tied customers instead of dropping some silently.
NULLS LAST keeps rows with no value at the end in both directions.

With no "hint", or no column to sort by, the operator does not apply. Nor
does it for a hint with no n when the question says "per X" ("earliest
order per customer"): that asks for a row per group, which one LIMIT over
all rows never gives (each_words.py, ANT-123). Nor for a row-level column
the question asks a total of that the candidate's rows do not already give
("lowest total quantity" on one order item of a product), or a SUM sorted
lowest first that may miss a group with no rows (total_rows.py, ANT-134).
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
from brutal_sql.runtime.operators.each_words import asks_per_group
from brutal_sql.runtime.operators.order_columns import choose_sort_item
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import (
    BIGINT_MAX,
    add_order_limit,
    has_ordering,
    is_plain_select,
    require_direction,
    require_row_count,
)
from brutal_sql.runtime.operators.total_rows import (
    lowest_total_fits,
    misses_a_total,
)

ORDER_LIMIT = "order_limit"
DEFAULT_ROW_COUNT = 1


@dataclass(frozen=True)
class OrderRequest:
    """What an order_limit hint asks for, checked: direction, n, sort column."""

    hint: Hint
    direction: str
    n: int
    sort_column: str | None = None


@dataclass(frozen=True)
class OrderLimit:
    """The ordering chosen for one candidate: its sort column, direction, n."""

    item: OutputItem
    direction: str
    n: int


class OrderLimitOperator(Operator):
    """Sort a candidate's rows and keep the first N, ties included."""

    name = ORDER_LIMIT

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the column roles come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the hint finds a column of the candidate to sort by.

        Returns False with no "hint" parameter. Raises OperatorError if a
        parameter has the wrong type, the direction is not ASC or DESC, or n
        is not a whole number of at least 1.
        """
        return self.choose(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the sorted, cut SQL and the phrase that says so.

        Raises OperatorError if the operator does not apply.
        """
        order = self.choose(candidate, parameters)
        if order is None:
            raise OperatorError(
                f"operator 'order_limit' does not apply to {candidate.candidate_id!r}"
            )
        sql = add_order_limit(
            candidate.sql_template, order.item.expression, order.direction, order.n
        )
        return Rewrite(
            sql_template=sql,
            slots=candidate.slots,
            value_slots=candidate.value_slots,
            phrase=order_phrase(order),
        )

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> OrderLimit | None:
        """Return the ordering for the candidate, or None if it does not apply.

        Raises OperatorError as applies_to does.
        """
        require_operator_input(candidate, parameters)
        request, question = read_order_parameters(parameters)
        if request is None or not is_plain_select(candidate.sql_template):
            return None
        if asks_per_group(request.hint, question):
            return None
        if has_ordering(candidate.sql_template):
            return None
        item = choose_sort_item(
            self._graph, candidate, request.hint.words, question, request.sort_column
        )
        if item is None:
            return None
        if not fits_totals(self._graph, candidate, item, request.direction, question):
            return None
        return OrderLimit(item, request.direction, request.n)


def fits_totals(
    graph: Graph,
    candidate: Candidate,
    item: OutputItem,
    direction: str,
    question: str | None,
) -> bool:
    """Return False for a row-level column the question asks a total of
    that the candidate's rows do not already give, or a SUM sorted lowest
    first that may miss a group (total_rows.py)."""
    if misses_a_total(graph, candidate, item, question):
        return False
    return direction != "ASC" or lowest_total_fits(graph, candidate, item)


def read_order_parameters(
    parameters: OperatorParameters,
) -> tuple[OrderRequest | None, str | None]:
    """Return the checked "hint" and "question" parameters, None when missing.

    The request is also None when its n is too large for SQL. Raises
    OperatorError, naming types only, if they have the wrong type, the hint
    is not an order_limit hint, or its parameters are not valid.
    """
    question = parameters.get("question")
    if question is not None and not isinstance(question, str):
        raise OperatorError(
            f"'question' must be a string, got {type(question).__name__}"
        )
    hint = parameters.get("hint")
    if hint is None:
        return None, question
    if not isinstance(hint, Hint) or hint.operator != ORDER_LIMIT:
        raise OperatorError(f"'hint' must be an {ORDER_LIMIT!r} Hint")
    return read_request(hint), question


def read_request(hint: Hint) -> OrderRequest | None:
    """Return the hint's direction, n (default 1) and sort column, checked.

    Returns None for a whole number n above BIGINT_MAX: a question can say
    "top 99999999999999999999", and that only means the operator does not
    apply, so the other operators are still tried. Raises OperatorError if
    direction is not ASC or DESC, n is not a whole number of at least 1, or
    sort_column is not a string.
    """
    direction = require_direction(hint.parameters.get("direction"))
    n = hint.parameters.get("n", DEFAULT_ROW_COUNT)
    if type(n) is int and n > BIGINT_MAX:
        return None
    n = require_row_count(n)
    sort_column = hint.parameters.get("sort_column")
    if sort_column is not None and not isinstance(sort_column, str):
        raise OperatorError(
            f"'sort_column' must be a string, got {type(sort_column).__name__}"
        )
    return OrderRequest(hint, direction, n, sort_column)


def order_phrase(order: OrderLimit) -> str:
    """Return the words the ordering adds to the sentence.

    "latest 2 by ordered at", "with the highest number of orders", "with the
    highest total amount", "top 3 by total amount" (and earliest, lowest,
    bottom). A COUNT reads by its words, "number of orders", so the phrase
    does not depend on whether the table's name is plural.
    """
    item, descending = order.item, order.direction == "DESC"
    count = "" if order.n == 1 else f" {order.n}"
    if item.role is ColumnRole.DATE and not item.is_aggregate:
        return f"{'latest' if descending else 'earliest'}{count} by {item.words}"
    if order.n > 1:
        return f"{'top' if descending else 'bottom'} {order.n} by {item.words}"
    return f"with the {'highest' if descending else 'lowest'} {item.words}"
