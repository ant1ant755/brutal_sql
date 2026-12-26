"""The day-gap filter on a previous-row date gap (ANT-122).

"orders placed more than 30 days after the previous order" keeps the rows
whose gap to the previous order is more than 30 days:

    SELECT * FROM (... AS "days_since_previous" ...) AS "windowed"
    WHERE "windowed"."days_since_previous" {op1} {value1}

with ">" and 30 bound, never written into the SQL. Exactly one form is
accepted:

    more than | less than | at least | at most  N  day(s)  since | after
    their | the  previous  <table>

where N is a whole number above 0 and <table> (singular or plural) is the
table the window runs over; no other table may be named outside the window
hint's words ("orders placed more than 3 days after the previous complaint"
is not about complaints), and no measure either ("change in total amount
more than 30 days after the previous order" is not a plain gap, so it is
refused rather than guessed). "their" also needs a partition ("per customer"):
without one, nothing says whose previous row it is. Every other phrase ("no
more than", "within 2 days of", "since previous order" with no article,
"previous holiday", "3 days after ordered", "the customer's previous
order") is not this filter: the plain window still applies without it.

The gap is the window's fractional number of days (window_sql.py), so
"more than 30 days" keeps a gap of 30.5 days and drops one of exactly 30.
"""

import re
from dataclasses import dataclass
from types import MappingProxyType

from brutal_sql.graph import ColumnRole, Graph, TableColumn, ValueSlot, ValueType
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.where_columns import mention_spans
from brutal_sql.runtime.operators.window_columns import WindowChoice, WindowRequest
from brutal_sql.runtime.operators.window_sql import DAYS_COLUMN, PREVIOUS, WINDOWED
from brutal_sql.runtime.operators.window_words import (
    blank_words,
    kind_words,
    names_a_measure,
    table_named_after,
    table_names,
)
from brutal_sql.runtime.value_model import Value, ValueKind

DAY_GAP = "day_gap"
"""The window operator's parameter that holds the N of the form."""
COMPARISON_PHRASES = MappingProxyType(
    {"more than": ">", "less than": "<", "at least": ">=", "at most": "<="}
)
"""The only comparison words of the form, and the comparison each means."""
FORM_COMPARISONS = tuple(COMPARISON_PHRASES.values())
FORM_REST = re.compile(
    r"(?P<joint>\s+days?\s+(?:since|after)\s+(?P<article>their|the)\s+)"
    r"(?P<kind>previous)(?!\w)",
    re.IGNORECASE,
)
"""What follows N in the form, up to and including "previous"."""
BLANK = re.compile(r"\s+")


@dataclass(frozen=True)
class DayGapForm:
    """Where the form is in the question.

    words are the comparison words, N and "days after the" (every word but
    "previous", which is the window hint's own); kind is "previous"; their
    is True for "their".
    """

    value: Value
    words: tuple[MatchedWords, ...]
    kind: MatchedWords
    their: bool


def day_gap_form(question: str, value: Value) -> DayGapForm | None:
    """Return the form value's number sits in, or None if it is not there.

    Only the words are read here; day_gap_fits checks N and the window.
    """
    comparison = value.comparison_words
    if value.kind is not ValueKind.NUMBER or comparison is None:
        return None
    phrase = BLANK.sub(" ", comparison.text.lower())
    if COMPARISON_PHRASES.get(phrase) != value.comparison:
        return None
    if question[comparison.end : value.words.start].strip():
        return None
    match = FORM_REST.match(question, value.words.end)
    if match is None:
        return None
    joint = MatchedWords(match.group("joint").strip(), *_stripped(match, "joint"))
    kind = MatchedWords(match.group("kind"), match.start("kind"), match.end("kind"))
    their = match.group("article").lower() == "their"
    return DayGapForm(value, (comparison, value.words, joint), kind, their)


def _stripped(match: re.Match[str], group: str) -> tuple[int, int]:
    """Return the start and end of the group without its outer spaces."""
    text, start = match.group(group), match.start(group)
    leading = len(text) - len(text.lstrip())
    return start + leading, start + len(text.rstrip())


def is_whole_day_count(value: Value) -> bool:
    """Return True if value is a whole number of days above 0."""
    return type(value.value) is int and value.value > 0


def day_gap_fits(graph: Graph, request: WindowRequest, choice: WindowChoice) -> bool:
    """Return True if request's day_gap is the form on choice's date gap, as
    the module docstring says."""
    value = request.day_gap
    form = None if value is None else day_gap_form(request.question, value)
    if form is None or not is_whole_day_count(form.value):
        return False
    if choice.kind != PREVIOUS or choice.target.role is not ColumnRole.DATE:
        return False
    kind = kind_words(request.hint)
    if kind is None or kind.end != form.kind.end:
        return False
    named = table_named_after(graph, request.question, form.kind.end)
    if named != choice.row_table:
        return False
    if names_another_table(graph, request.question, request.hint, named):
        return False
    if names_a_measure(graph, blank_words(request.question, request.hint.words)):
        return False
    return not form.their or choice.partition is not None


def names_another_table(graph: Graph, question: str, hint: Hint, table: str) -> bool:
    """Return True if question names a graph table other than table outside
    the hint's words: "orders placed more than 3 days after the previous
    complaint" asks about orders, so the complaints' gaps never answer it.

    A name inside one of table's own names ("order" in "order items") does
    not count.
    """
    text = blank_words(question, hint.words)
    own = mention_spans(text, table_names(table))
    return any(
        not any(start <= found[0] and found[1] <= end for start, end in own)
        for node in graph.nodes
        if node.name != table
        for found in mention_spans(text, table_names(node.name))
    )


def day_gap_slot(number: int, comparison: str) -> ValueSlot:
    """Return value slot number on "windowed"."days_since_previous".

    Raises OperatorError if comparison is not one of the form's comparisons.
    """
    if type(comparison) is not str or comparison not in FORM_COMPARISONS:
        raise OperatorError(f"comparison must be one of {FORM_COMPARISONS}")
    target = TableColumn(WINDOWED, DAYS_COLUMN)
    return ValueSlot(f"value{number}", target, ValueType.NUMBER, (comparison,))
