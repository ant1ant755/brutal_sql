"""The previous-row and running-total operator (M5.12, pattern 15).

    "orders with time since previous order per customer" on
        SELECT "orders"."id", "orders"."customer_id", "orders"."ordered_at"
        FROM "joins_shop"."orders" AS "orders"
    -> SELECT * FROM (
       SELECT ..., CASE WHEN ... THEN (EXTRACT(EPOCH FROM "orders"."ordered_at")
           - EXTRACT(EPOCH FROM LAG("orders"."ordered_at") OVER (PARTITION BY
           "orders"."customer_id" ORDER BY "orders"."ordered_at" ASC NULLS LAST,
           "orders"."id" ASC))) / 86400 END AS "days_since_previous"
       FROM "joins_shop"."orders" AS "orders"
       ) AS "windowed"
       phrase "with time since previous order per customer"

    "orders with running total of total amount per customer"
    -> SUM("orders"."total_amount") OVER (... ROWS BETWEEN UNBOUNDED
       PRECEDING AND CURRENT ROW) AS "running_total"
       phrase "with running total of total amount per customer"

The parameters are "hint", a window Hint (read_hints, or
possessive_window_hint), "question", the text it came from, and optionally
"value", a Value of extract_values that filters a running total or a
change in the outer query ("running total of total amount per customer is
more than 10"): the value is bound to a new value slot, never written into
the SQL. A value that is not a filter on the window value
(window_filter.is_window_filter) means the operator does not apply; call it
without "value" for the unfiltered version. A date gap is never filtered:
a number of days given as its "value" is left out, so "more than 30 days
since previous order" gets the plain gap with or without "value" (the
day-gap filter is ANT-122). Any other value on a date gap ("total amount
more than 30") still means the operator does not apply.

Which columns, and where the operator applies, is in window_columns.py;
the SQL is in window_sql.py. The result is always wrapped, so nothing is
added to it afterwards.

applies_to never raises on what the question gave: an unknown kind, a bad
partition word, or a question that is not a string only means it does not
apply. A candidate that is not a Candidate, parameters that are not a
mapping, a "hint" that is not a window Hint, or a "value" that is not a
Value raise OperatorError.
"""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph, ValueSlot
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operator import (
    Operator,
    OperatorError,
    OperatorParameters,
    Rewrite,
    require_operator_input,
)
from brutal_sql.runtime.operators.where_filter import COMPARISON_WORDS, next_slot_number
from brutal_sql.runtime.operators.window_columns import (
    WindowChoice,
    WindowRequest,
    choose_window,
)
from brutal_sql.runtime.operators.window_filter import is_day_count, is_window_filter
from brutal_sql.runtime.operators.window_sql import (
    KINDS,
    RUNNING_TOTAL,
    window_slot,
    wrap_window,
)
from brutal_sql.runtime.operators.window_words import WINDOW, table_names
from brutal_sql.runtime.value_model import Value

FILTERED = "_filtered"


class WindowOperator(Operator):
    """Add the previous row's difference or a running total to each row."""

    name = WINDOW

    def __init__(self, graph: Graph) -> None:
        """Keep the graph the column roles and tables come from.

        Raises OperatorError if graph is not a Graph.
        """
        if not isinstance(graph, Graph):
            raise OperatorError(f"graph must be a Graph, got {type(graph).__name__}")
        self._graph = graph

    def applies_to(self, candidate: Candidate, parameters: OperatorParameters) -> bool:
        """Return True if the hint finds its columns in the candidate.

        Returns False with no "hint", or when the hint, question or value
        is not usable. Raises OperatorError as the module docstring says.
        """
        return self.choose(candidate, parameters) is not None

    def rewrite(self, candidate: Candidate, parameters: OperatorParameters) -> Rewrite:
        """Return the wrapped SQL, its phrase and, with a value, its slot.

        Raises OperatorError if the operator does not apply.
        """
        choice = self.choose(candidate, parameters)
        if choice is None:
            raise OperatorError(
                f"operator {WINDOW!r} does not apply to {candidate.candidate_id!r}"
            )
        value = _filter_value(choice, read_window_request(parameters))
        if value is None:
            return _rewrite(candidate, choice, None, window_phrase(choice))
        slot = window_slot(
            next_slot_number(candidate), choice.spec.column, value.comparison
        )
        return _rewrite(candidate, choice, (slot, value), window_phrase(choice, value))

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> WindowChoice | None:
        """Return the window for the candidate, or None if it does not apply."""
        require_operator_input(candidate, parameters)
        request = read_window_request(parameters)
        if request is None:
            return None
        choice = choose_window(self._graph, candidate, request)
        if choice is None or _filter_value(choice, request) is None:
            return choice
        fits = is_window_filter(
            self._graph, request.question, request.value, request.hint, choice.target
        )
        return choice if fits else None


def _filter_value(choice: WindowChoice, request: WindowRequest | None) -> Value | None:
    """Return the request's value, or None if there is none or it is a number
    of days on a date gap: that one is left out, as a date gap is never
    filtered (ANT-122)."""
    value = request.value if request is not None else None
    if value is None or choice.target.role is not ColumnRole.DATE:
        return value
    return None if is_day_count(request.question, value) else value


def _rewrite(
    candidate: Candidate,
    choice: WindowChoice,
    filtered: tuple[ValueSlot, Value] | None,
    phrase: str,
) -> Rewrite:
    """Return the rewrite of choice; filtered is (slot, value) or None."""
    slot = filtered[0] if filtered else None
    added = (slot,) if slot else ()
    return Rewrite(
        sql_template=wrap_window(candidate.sql_template, choice.spec, slot),
        slots=candidate.slots + tuple(s.slot_id for s in added),
        value_slots=candidate.value_slots + added,
        phrase=phrase,
        output_columns=candidate.output_columns + (choice.spec.column,),
        variant=choice.kind + (FILTERED if slot else ""),
        bound_values=((slot.slot_id, filtered[1].value),) if slot else (),
    )


def read_window_request(parameters: OperatorParameters) -> WindowRequest | None:
    """Return the checked hint, question and value, or None if not usable.

    Raises OperatorError only if "hint" is there but is not a window Hint,
    or "value" is there but is not a Value: those are a caller's mistakes.
    """
    hint, question = parameters.get("hint"), parameters.get("question")
    value = parameters.get("value")
    if hint is None:
        return None
    if not isinstance(hint, Hint) or hint.operator != WINDOW:
        raise OperatorError(f"'hint' must be a {WINDOW!r} Hint")
    if value is not None and not isinstance(value, Value):
        raise OperatorError(f"'value' must be a Value, got {type(value).__name__}")
    if not isinstance(question, str) or not _words_in(question, hint):
        return None
    kind, partition = hint.parameters.get("kind"), hint.parameters.get("partition")
    if type(kind) is not str or kind not in KINDS:
        return None
    if partition is not None and (not isinstance(partition, str) or not partition):
        return None
    return WindowRequest(hint, KINDS[KINDS.index(kind)], partition, question, value)


def _words_in(question: str, hint: Hint) -> bool:
    """Return True if every matched word of hint is where it says in question."""
    return all(question[w.start : w.end] == w.text for w in hint.words)


def window_phrase(choice: WindowChoice, value: Value | None = None) -> str:
    """Return the words the window adds to the sentence.

    "with time since previous order per customer", "with change in total
    amount since previous order", "with running total of total amount per
    customer", and with a value ", greater than 10". Every word comes
    from the schema or the parsed number, never the question's text.
    """
    target, row = choice.target, table_names(choice.row_table)[-1]
    if choice.kind == RUNNING_TOTAL:
        start = f"with running total of {target.words}"
    elif target.role is ColumnRole.DATE:
        start = f"with time since previous {row}"
    else:
        start = f"with change in {target.words} since previous {row}"
    group = f" per {choice.partition.words}" if choice.partition else ""
    if value is None:
        return start + group
    return f"{start}{group}, {COMPARISON_WORDS[value.comparison]} {value.value}"
