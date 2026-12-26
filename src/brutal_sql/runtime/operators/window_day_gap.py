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
table the window runs over. Besides the form, the window hint's words
(the partition, "per customer") and the row table's names, the question may
hold only filler words ("placed", "show all"): another table ("orders placed
more than 3 days after the previous complaint", "orders of customers from
DE ..."), a measure or a filter word means the filter is refused, so no part
of the question is silently dropped. "their" also needs a partition
("per customer"):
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
from brutal_sql.runtime.operators.ratio_words import plural
from brutal_sql.runtime.operators.where_columns import mention_spans
from brutal_sql.runtime.operators.window_columns import WindowChoice, WindowRequest
from brutal_sql.runtime.operators.window_sql import DAYS_COLUMN, PREVIOUS, WINDOWED
from brutal_sql.runtime.operators.window_words import (
    WORD,
    blank_words,
    kind_words,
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
FILLER_WORDS = frozenset(
    {
        "placed",
        "made",
        "created",
        "submitted",
        "filed",
        "logged",
        "raised",
        "happened",
        "came",
        "with",
        "that",
        "which",
        "were",
        "was",
        "are",
        "is",
        "been",
        "the",
        "all",
        "show",
        "list",
        "find",
        "give",
        "get",
        "me",
        "those",
        "these",
        "every",
        "for",
    }
)
"""The only words a day-gap question may hold besides the form, the window
hint and the row table's names: "orders placed ...", "show all orders
with ..."."""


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
    if not has_only_form_words(request.question, request.hint, form, named):
        return False
    return not form.their or choice.partition is not None


def has_only_form_words(
    question: str, hint: Hint, form: DayGapForm, table: str
) -> bool:
    """Return True if every word of question outside the hint's words, the
    form's words and the names of table (singular or plural) is one of
    FILLER_WORDS.

    "orders placed more than 3 days after the previous order" has only
    "placed" left. "orders of customers from DE ...", "... after the previous
    complaint" on complaints, or "change in total amount ..." keep words the
    day gap does not answer (another table, a filter, a measure), so the
    filter is refused rather than answering a part of the question.
    Numbers are not words here: a number left over is its own Value, which
    the answer must still use (answer.covers_values).
    """
    text = blank_words(question, (*hint.words, *form.words)).lower()
    names = table_names(table)
    spans = mention_spans(text, list({*names, *(plural(name) for name in names)}))
    words = [MatchedWords(text[start:end], start, end) for start, end in spans]
    left = blank_words(text, words)
    return all(word in FILLER_WORDS for word in WORD.findall(left))


def day_gap_slot(number: int, comparison: str) -> ValueSlot:
    """Return value slot number on "windowed"."days_since_previous".

    Raises OperatorError if comparison is not one of the form's comparisons.
    """
    if type(comparison) is not str or comparison not in FORM_COMPARISONS:
        raise OperatorError(f"comparison must be one of {FORM_COMPARISONS}")
    target = TableColumn(WINDOWED, DAYS_COLUMN)
    return ValueSlot(f"value{number}", target, ValueType.NUMBER, (comparison,))
