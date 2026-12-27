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
possessive_window_hint, or subject_window_hint of window_subject.py, ANT-133),
"question", the text it came from, and optionally
"value", a Value of extract_values that filters a running total or a
change in the outer query ("running total of total amount per customer is
more than 10"): the value is bound to a new value slot, never written into
the SQL. A value that is not a filter on the window value
(window_filter.is_window_filter) means the operator does not apply; call it
without "value" for the unfiltered version. A date gap is never filtered
through "value": a number of days given as its "value" is left out, so
"more than 30 days since previous order" gets the plain gap with or without
"value". Any other value on a date gap ("total amount more than 30") still
means the operator does not apply.

A date gap is filtered through "day_gap" instead (ANT-122): the Value N of
"more than N days after the previous order", the one form
window_day_gap.py accepts. It is bound to a new value slot on the gap
("WHERE "windowed"."days_since_previous" {opN} {valueN}"). A "day_gap" that
is not that form on the candidate's date gap means the operator does not
apply; "value" and "day_gap" together raise OperatorError.

Which columns, and where the operator applies, is in window_columns.py;
the SQL is in window_sql.py. The result is always wrapped, so nothing is
added to it afterwards.

applies_to never raises on what the question gave: an unknown kind, a bad
partition word, or a question that is not a string only means it does not
apply. A candidate that is not a Candidate, parameters that are not a
mapping, a "hint" that is not a window Hint, a "value" or "day_gap" that
is not a Value, or both of them raise OperatorError.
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
from brutal_sql.runtime.operators.window_day_gap import (
    COMPARISON_PHRASES,
    DAY_GAP,
    day_gap_fits,
    day_gap_slot,
)
from brutal_sql.runtime.operators.window_filter import is_day_count, is_window_filter
from brutal_sql.runtime.operators.window_previous_word import names_what_follows
from brutal_sql.runtime.operators.window_sql import (
    KINDS,
    RUNNING_TOTAL,
    window_slot,
    wrap_window,
)
from brutal_sql.runtime.operators.window_subject import (
    SUBJECT_RULE,
    distinct_subject,
    subject_fits,
)
from brutal_sql.runtime.operators.window_words import WINDOW, table_names
from brutal_sql.runtime.value_model import Value

FILTERED = "_filtered"
DAY_GAP_WORDS = {sign: words for words, sign in COMPARISON_PHRASES.items()}
"""How a day gap's comparison reads in the phrase: ">" is "more than"."""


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
        request = read_window_request(parameters)
        value = request.day_gap
        if value is None:
            value = _filter_value(choice, request)
        if value is None:
            return _rewrite(candidate, choice, None, window_phrase(choice))
        slot = _value_slot(candidate, choice, value)
        found = _rewrite(candidate, choice, (slot, value), window_phrase(choice, value))
        if request.hint.rule != SUBJECT_RULE:
            return found
        return distinct_subject(self._graph, candidate, request, found)

    def hint_names_a_row(self, hint: Hint, question: str) -> bool:
        """Return False if hint's "previous" is followed by a word that names
        nothing in the graph ("previous holiday"), as
        window_previous_word.py says; the pipeline then skips the hint."""
        return names_what_follows(self._graph, hint, question)

    def choose(
        self, candidate: Candidate, parameters: OperatorParameters
    ) -> WindowChoice | None:
        """Return the window for the candidate, or None if it does not apply."""
        require_operator_input(candidate, parameters)
        request = read_window_request(parameters)
        if request is None:
            return None
        choice = choose_window(self._graph, candidate, request)
        if choice is not None and not subject_fits(
            self._graph, candidate, request, choice
        ):
            return None
        if choice is not None and request.day_gap is not None:
            return choice if day_gap_fits(self._graph, request, choice) else None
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


def _value_slot(candidate: Candidate, choice: WindowChoice, value: Value) -> ValueSlot:
    """Return the next value slot for value: on the date gap (a day_gap, the
    only value a date gap keeps) or on the running total or change."""
    number = next_slot_number(candidate)
    if choice.target.role is ColumnRole.DATE:
        return day_gap_slot(number, value.comparison)
    return window_slot(number, choice.spec.column, value.comparison)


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
    """Return the checked hint, question, value and day gap, or None if not
    usable.

    Raises OperatorError only if "hint" is there but is not a window Hint,
    "value" or "day_gap" is there but is not a Value, or both are there:
    those are a caller's mistakes.
    """
    hint, question = parameters.get("hint"), parameters.get("question")
    if hint is None:
        return None
    if not isinstance(hint, Hint) or hint.operator != WINDOW:
        raise OperatorError(f"'hint' must be a {WINDOW!r} Hint")
    value, day_gap = _values(parameters)
    if not isinstance(question, str) or not _words_in(question, hint):
        return None
    kind, partition = hint.parameters.get("kind"), hint.parameters.get("partition")
    if type(kind) is not str or kind not in KINDS:
        return None
    if partition is not None and (not isinstance(partition, str) or not partition):
        return None
    kind = KINDS[KINDS.index(kind)]
    return WindowRequest(hint, kind, partition, question, value, day_gap)


def _values(parameters: OperatorParameters) -> tuple[Value | None, Value | None]:
    """Return the "value" and "day_gap" parameters.

    Raises OperatorError if either is there but is not a Value, or both are.
    """
    found = (parameters.get("value"), parameters.get(DAY_GAP))
    for name, value in zip(("value", DAY_GAP), found):
        if value is not None and not isinstance(value, Value):
            raise OperatorError(f"{name!r} must be a Value, got {type(value).__name__}")
    if None not in found:
        raise OperatorError(f"give 'value' or {DAY_GAP!r}, not both")
    return found


def _words_in(question: str, hint: Hint) -> bool:
    """Return True if every matched word of hint is where it says in question."""
    return all(question[w.start : w.end] == w.text for w in hint.words)


def window_phrase(choice: WindowChoice, value: Value | None = None) -> str:
    """Return the words the window adds to the sentence.

    "with time since previous order per customer", "with change in total
    amount since previous order", "with running total of total amount per
    customer", and with a value ", greater than 10". A day gap reads
    "with more than 30 days since previous order per customer". Every word
    comes from the schema or the parsed number, never the question's text.
    """
    target, row = choice.target, table_names(choice.row_table)[-1]
    if value is not None and target.role is ColumnRole.DATE:
        return _day_gap_phrase(choice, value, row)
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


def _day_gap_phrase(choice: WindowChoice, value: Value, row: str) -> str:
    """Return "with more than 30 days since previous order per customer"."""
    words = DAY_GAP_WORDS[value.comparison]
    group = f" per {choice.partition.words}" if choice.partition else ""
    days = "day" if value.value == 1 else "days"
    return f"with {words} {value.value} {days} since previous {row}{group}"
