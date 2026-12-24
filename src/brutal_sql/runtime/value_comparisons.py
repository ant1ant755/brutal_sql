"""Pair the values of a question with its comparison words (M5.04).

The comparison words come from the WHERE hints (M5.02). A comparison goes
with the first value after it, when only spaces or a currency sign lie
between them:

    "more than 3 orders"   -> 3 with ">"
    "after March 2024"     -> [2024-03-01, 2024-04-01) with ">"
    "between 10 and 20"    -> 10 with ">=", 20 with "<="

BETWEEN needs two values of the same kind joined by "and"; otherwise
neither is paired.

"over", "above", "under" and "below" are no hint words, since alone they
name no comparison ("employees under manager 2", "above the customer's
average", "over the last 30 days"). A number right after one of
them, with the same gap, takes its comparison (ANT-123):

    "total amount over 10"   -> 10 with ">"
    "total amount below 7.5" -> 7.5 with "<"

A value already paired by a WHERE hint keeps that comparison. Only numbers
are paired: "orders over March 2024" keeps meaning during March, and an
enum label can only be equal to a column.

A negation right before the word ("not", "never", "no" or a word ending
in "n't", with any spaces) turns it around: "not over 7" is "<=" 7 and
"isn't under 7" is ">=" 7, with the negation in the comparison words. A
negation one or two words before it ("not much over 7") is unclear: the
value is left unpaired
and has_unclear_negation says so, so WHERE does not apply and the question
is refused, never bound "=" or the opposite comparison.

A negation that governs a value's comparison words from further back is
unclear too (ANT-126): "not after March 2024", "orders that are not in
any way over 7". It governs them when no clause boundary ("and", "with",
"that", "placed", ...) lies between the word it negates and them. A
negation of a table or relationship ("no complaints", "never ordered",
"without complaints") followed by a boundary is an anti-join phrase and
leaves a later filter alone: "orders with no complaints and total amount
more than 7". is_unclear_comparison says so, and the question is
refused. So does a year after a bare word ("over 2024", is_bare_year):
WHERE refuses it unless the question names the column it filters.

plain_comparisons rewrites the paired words as the hint words they mean
("under 7" -> "less than 7", "not over 7" -> "at most 7"), so a question is
scored exactly as its "less than" form is.
Which end of a date range a comparison uses is the WHERE operator's choice.
"""

import re
from collections.abc import Sequence

from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.value_model import COMPARISONS, Value, ValueKind

BETWEEN = "BETWEEN"
GAP = re.compile(r"[\s$€£]*")
BETWEEN_LINK = re.compile(r"\s+and\s+", re.IGNORECASE)
BARE_COMPARISONS = {"over": ">", "above": ">", "under": "<", "below": "<"}
"""Words that compare only the value right after them."""
NEGATED_COMPARISONS = {">": "<=", "<": ">="}
"""What a negated bare word means: "not over" is "<=", "not under" ">="."""
BARE_WORD = re.compile(
    r"(?<!\w)(" + "|".join(BARE_COMPARISONS) + r")" + GAP.pattern + r"$",
    re.IGNORECASE,
)
"""A bare comparison word right at the end of the text."""
NEGATION = r"(?<!\w)(?:not|never|no|\w+n['\u2019]t)"
NEGATION_RIGHT_BEFORE = re.compile(NEGATION + r"\s+$", re.IGNORECASE)
NEGATION_NEARBY = re.compile(NEGATION + r"(?:\s+[\w'-]+){1,2}\s+$", re.IGNORECASE)
"""A negation one or two words before a bare word: unclear, so refused."""
GOVERNING_NEGATION = re.compile(
    r"(?<!\w)(?:not|never|no|without|\w+n['\u2019]t)(?!\w)", re.IGNORECASE
)
"""A negation that may govern a later comparison; "without" counts as "no"."""
CLAUSE_BOUNDARY = re.compile(
    r"(?<!\w)(?:and|with|that|placed|which|who|whose|where|while|but)(?!\w)",
    re.IGNORECASE,
)
"""A word that starts a new clause: a negation before it governs only its own."""
FIRST_WORD = re.compile(r"\s*[\w'-]+")
YEARS = range(1900, 2100)
"""The numbers a year may be, as value_dates reads them."""
PLAIN_WORDS = {">": "more than", "<": "less than", ">=": "at least", "<=": "at most"}


def where_comparisons(hints: Sequence[Hint]) -> list[tuple[str, MatchedWords]]:
    """Return each comparison of the WHERE hints with its words, by position."""
    found = [
        (hint.parameters["comparison"], words)
        for hint in hints
        if hint.operator == "where"
        and hint.parameters.get("comparison") in (*COMPARISONS, BETWEEN)
        for words in hint.words
    ]
    return sorted(found, key=lambda pair: pair[1].start)


def pair_comparisons(
    question: str, values: Sequence[Value], hints: Sequence[Hint]
) -> list[Value]:
    """Return the values, each paired with the comparison that comes before it.

    values must be ordered by position. A value with no comparison before
    it keeps comparison None.
    """
    paired = list(values)
    for comparison, words in where_comparisons(hints):
        targets = _values_after(question, paired, words.end)
        if comparison == BETWEEN:
            _pair_between(question, paired, targets, words)
            continue
        for index in targets:
            paired[index] = paired[index].with_comparison(comparison, words)
    return [pair_bare_comparison(question, value) for value in paired]


def pair_bare_comparison(question: str, value: Value) -> Value:
    """Return value paired with the "over" / "under" word right before it.

    A negation right before the word turns the comparison around. A value
    with a comparison, a value that is not a number, one with no such word
    right before it (only spaces or a currency sign between), or one with
    an unclear negation (has_unclear_negation) is returned as it is.
    """
    match = _bare_word(question, value)
    if match is None:
        return value
    comparison = BARE_COMPARISONS[match.group(1).lower()]
    start = match.start(1)
    negation = NEGATION_RIGHT_BEFORE.search(question[:start])
    if negation is not None:
        comparison, start = NEGATED_COMPARISONS[comparison], negation.start()
    elif NEGATION_NEARBY.search(question[:start]):
        return value
    words = MatchedWords(question[start : match.end(1)], start, match.end(1))
    return value.with_comparison(comparison, words)


def _bare_word(question: str, value: Value) -> re.Match[str] | None:
    """Return the bare word right before an unpaired number, or None."""
    if value.comparison is not None or value.kind is not ValueKind.NUMBER:
        return None
    return BARE_WORD.search(question[: value.words.start])


def has_unclear_negation(question: str, value: Value) -> bool:
    """Return True if a negation one or two words before the value's bare
    word leaves it unpaired ("not much over 7"): such a value must not be
    bound at all."""
    match = _bare_word(question, value)
    if match is None:
        return False
    before = question[: match.start(1)]
    return not NEGATION_RIGHT_BEFORE.search(before) and bool(
        NEGATION_NEARBY.search(before)
    )


def is_unclear_comparison(question: str, value: Value) -> bool:
    """Return True if a negation makes the value's comparison unclear: one a
    word or two before its bare word (has_unclear_negation), or one before
    its comparison words that governs them (governs_what_follows): "not
    after March 2024", "not in any way over 7". Words that start with the
    negation ("not over 7", "no more than 7") are clear, and so is an
    anti-join phrase before a clause boundary ("no complaints and total
    amount more than 7"). Such a value must not be bound."""
    if has_unclear_negation(question, value):
        return True
    words = value.comparison_words
    if words is None:
        return False
    return governs_what_follows(question[: words.start])


def governs_what_follows(text: str) -> bool:
    """Return True if the last negation in text reaches the end of text.

    It does unless a clause boundary comes after the word it negates:
    "orders with no complaints and " gives False, "orders that are not in
    any way " and "orders not placed " give True, text with no negation
    False.
    """
    negations = list(GOVERNING_NEGATION.finditer(text))
    if not negations:
        return False
    rest = text[negations[-1].end() :]
    negated = FIRST_WORD.match(rest)
    if negated is None or CLAUSE_BOUNDARY.fullmatch(negated.group(0).strip()):
        return True
    return CLAUSE_BOUNDARY.search(rest[negated.end() :]) is None


def is_bare_year(value: Value) -> bool:
    """Return True if value is a whole number from 1900 to 2099 paired by a
    bare word only ("over 2024"): it may be a year, not an amount."""
    words = value.comparison_words
    if value.kind is not ValueKind.NUMBER or words is None:
        return False
    if not isinstance(value.value, int) or value.value not in YEARS:
        return False
    return _is_bare(words.text)


def plain_comparisons(question: str, values: Sequence[Value]) -> str:
    """Return question with each paired bare word written as its hint words.

    "orders with total amount under 7" gives "orders with total amount less
    than 7"; words a WHERE hint paired, values with no comparison, and a
    year after a bare word ("over 2024", is_bare_year: WHERE checks it on
    the bare word) stay.
    """
    spans = sorted(
        (
            (value.comparison_words, PLAIN_WORDS[value.comparison])
            for value in values
            if value.comparison_words is not None
            and value.comparison in PLAIN_WORDS
            and _is_bare(value.comparison_words.text)
            and not is_bare_year(value)
        ),
        key=lambda span: span[0].start,
    )
    for words, plain in reversed(spans):
        question = question[: words.start] + plain + question[words.end :]
    return question


def _is_bare(text: str) -> bool:
    """Return True if comparison words end with a bare comparison word."""
    words = text.split()
    return bool(words) and words[-1].lower() in BARE_COMPARISONS


def _values_after(
    question: str, values: list[Value], position: int, gap: re.Pattern[str] = GAP
) -> list[int]:
    """Return the indexes of the first values after position, if gap fits.

    gap must match all the text between position and those values. Several
    values share a start when one enum span has two labels.
    """
    following = [i for i, v in enumerate(values) if v.words.start >= position]
    if not following:
        return []
    start = values[following[0]].words.start
    if not gap.fullmatch(question[position:start]):
        return []
    return [index for index in following if values[index].words.start == start]


def _pair_between(
    question: str, values: list[Value], lows: list[int], words: MatchedWords
) -> None:
    """Pair "between A and B": A gets >= and B gets <=, if A and B are alike."""
    if not lows:
        return
    low_end = values[lows[0]].words.end
    highs = _values_after(question, values, low_end, BETWEEN_LINK)
    if not highs or values[highs[0]].kind is not values[lows[0]].kind:
        return
    for index in lows:
        values[index] = values[index].with_comparison(">=", words)
    for index in highs:
        values[index] = values[index].with_comparison("<=", words)
