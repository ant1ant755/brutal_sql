"""Choose each AGG slot's function from the question's hints (M5.06).

Each agg_fill hint (M5.02) names a function (SUM, AVG, MIN or MAX) and the
words that gave it. A slot takes the function whose words sit nearest to the
slot's column name in the question:

    "average price and total quantity" -> AVG on price, SUM on quantity

A hint directly before the column's name ("average total amount", only "of"
or "the" between) wins over a nearer one, so the "total" inside the name
"total amount" counts only when nothing qualifies the name. A hint directly
before (or inside) another slot's column name belongs to that slot only:
"average price and quantity" is AVG on price, and quantity, with no hint of
its own, is expanded. A slot whose column the question does not name takes
the hints no named slot took; one function is used as it is, several mean
the slot is expanded to all four functions, and re-scoring (M5.15) picks.

A superlative is a MAX or MIN hint whose words also gave an order_limit hint
with n: "the most", "the highest", "the least" (not "first", "latest" or
"largest", which keep their MAX or MIN and pass no ordering). When each row
is an entity (a customer, a country), a superlative has two readings, and
the slot gets both options (design doc, "Ambiguous hints"; ANT-105 DoD 3):

* ranking: SUM (or the slot's other hint), with the order_limit hint passed
  on for M5.07 and the slot's output column as its sort column. "which
  customer spent the most" is SUM, sorted descending, first row;
* value: the superlative's own MAX or MIN ("the highest total amount").

The ranking reading comes first unless the superlative sits directly before
the slot's column. On a single total row, a superlative is just MAX or MIN.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from types import MappingProxyType

from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators.agg_slots import AggSlotColumn
from brutal_sql.runtime.operators.where_columns import mention_spans
from brutal_sql.sql import AGG_FUNCTIONS

AGG_FILL = "agg_fill"
ORDER_LIMIT = "order_limit"
EXPANDED = ("SUM", "AVG", "MIN", "MAX")
"""The four functions an expanded slot is tried with, in this order."""
RANKING_FUNCTIONS = frozenset({"MAX", "MIN"})
LINKING_WORDS = frozenset({"of", "the"})
"""Words that may sit between a hint and the column name it qualifies."""
Span = tuple[int, int]


@dataclass(frozen=True)
class AggHintWord:
    """One place in the question that names an AGG function.

    order_hint is the order_limit hint the same words gave, if any.
    """

    function: str
    words: MatchedWords
    order_hint: Hint | None


@dataclass(frozen=True)
class SlotOption:
    """One function a slot is tried with, and the ordering it passes on."""

    function: str
    order_hint: Hint | None = None


@dataclass(frozen=True)
class SlotChoice:
    """The options one AGG slot is tried with.

    options has one entry for a chosen slot, two for a superlative (ranking
    and value readings) and four for an expanded slot (is_expanded).
    """

    slot_id: str
    options: tuple[SlotOption, ...]
    is_expanded: bool = False

    @property
    def functions(self) -> tuple[str, ...]:
        """Return the options' functions, in order."""
        return tuple(option.function for option in self.options)


def expanded_choice(slot_id: str) -> SlotChoice:
    """Return the choice that tries the slot with SUM, AVG, MIN and MAX."""
    return SlotChoice(slot_id, tuple(SlotOption(f) for f in EXPANDED), True)


def agg_hint_words(hints: Sequence[Hint]) -> list[AggHintWord]:
    """Return every place an agg_fill hint matched, in question order.

    Raises OperatorError if a hint's function is not SUM, AVG, MIN or MAX.
    """
    orders = [hint for hint in hints if hint.operator == ORDER_LIMIT]
    found = []
    for hint in hints:
        if hint.operator != AGG_FILL:
            continue
        function = hint.parameters.get("function")
        if type(function) is not str or function not in AGG_FUNCTIONS:
            raise OperatorError("an agg_fill hint must name SUM, AVG, MIN or MAX")
        for words in hint.words:
            partner = next((order for order in orders if words in order.words), None)
            found.append(AggHintWord(function, words, partner))
    return sorted(found, key=lambda word: word.words.start)


def choose_functions(
    slots: Sequence[AggSlotColumn],
    question: str | None,
    hints: Sequence[Hint],
    ranks_rows: bool,
) -> tuple[SlotChoice, ...]:
    """Return the choice for each slot, in slot order (module docstring).

    ranks_rows is True when each row of the candidate is an entity, so a
    superlative also ranks the rows. Raises OperatorError as agg_hint_words
    does.
    """
    text = question or ""
    words = agg_hint_words(hints)
    spans = {slot.slot_id: mention_spans(text, slot.names) for slot in slots}
    picked = {
        slot_id: _nearest(slot_id, spans, words, text)
        for slot_id, found in spans.items()
        if found
    }
    free = [word for word in words if word not in picked.values()]
    return tuple(
        (
            _named_choice(
                slot, spans[slot.slot_id], picked.get(slot.slot_id), text, ranks_rows
            )
            if spans[slot.slot_id]
            else _free_choice(slot, free, ranks_rows)
        )
        for slot in slots
    )


def is_superlative(word: AggHintWord) -> bool:
    """Return True for MAX or MIN whose ordering keeps the first n rows."""
    return (
        word.function in RANKING_FUNCTIONS
        and word.order_hint is not None
        and "n" in word.order_hint.parameters
    )


def _named_choice(
    slot: AggSlotColumn,
    spans: list[Span],
    word: AggHintWord | None,
    question: str,
    ranks_rows: bool,
) -> SlotChoice:
    """Return the choice of a slot the question names, from its hint word."""
    if word is None:
        return expanded_choice(slot.slot_id)
    if not (ranks_rows and is_superlative(word)):
        return SlotChoice(slot.slot_id, (SlotOption(word.function),))
    ranking = SlotOption("SUM", _sort_by(word.order_hint, slot))
    value = SlotOption(word.function)
    if _is_directly_before(word.words, spans, question):
        return SlotChoice(slot.slot_id, (value, ranking))
    return SlotChoice(slot.slot_id, (ranking, value))


def _free_choice(
    slot: AggSlotColumn, free: list[AggHintWord], ranks_rows: bool
) -> SlotChoice:
    """Return the choice of a slot the question does not name."""
    superlatives = [word for word in free if ranks_rows and is_superlative(word)]
    plain = {word.function for word in free if word not in superlatives}
    if len(plain) > 1 or not (plain or superlatives):
        return expanded_choice(slot.slot_id)
    base = next(iter(plain), "SUM")
    if not superlatives:
        return SlotChoice(slot.slot_id, (SlotOption(base),))
    first = superlatives[0]
    options = [SlotOption(base, _sort_by(first.order_hint, slot))]
    if first.function != base:
        options.append(SlotOption(first.function))
    return SlotChoice(slot.slot_id, tuple(options))


def _sort_by(hint: Hint, slot: AggSlotColumn) -> Hint:
    """Return the order_limit hint with the slot's output column to sort by."""
    parameters = dict(hint.parameters)
    if slot.output_column is not None:
        parameters["sort_column"] = slot.output_column
    return Hint(hint.operator, MappingProxyType(parameters), hint.words, hint.rule)


def _nearest(
    slot_id: str,
    spans: dict[str, list[Span]],
    words: list[AggHintWord],
    question: str,
) -> AggHintWord | None:
    """Return the hint word for a named column, or None (module docstring).

    A word directly before or inside another slot's mention is left to it.
    """
    own = spans[slot_id]
    others = [
        span for other, found in spans.items() if other != slot_id for span in found
    ]
    usable = [
        word
        for word in words
        if _is_directly_before(word.words, own, question)
        or not _claims(word.words, others, question)
    ]
    direct = [w for w in usable if _is_directly_before(w.words, own, question)]
    return min(
        direct or usable,
        key=lambda word: (_distance(word.words, own), word.words.start),
        default=None,
    )


def _claims(words: MatchedWords, spans: list[Span], question: str) -> bool:
    """Return True if words sit directly before or inside one of spans."""
    inside = any(start <= words.start and words.end <= end for start, end in spans)
    return inside or _is_directly_before(words, spans, question)


def _is_directly_before(words: MatchedWords, spans: list[Span], question: str) -> bool:
    """Return True if only "of" or "the" sit between words and a mention."""
    return any(
        words.end <= start
        and set(question[words.end : start].lower().split()) <= LINKING_WORDS
        for start, _ in spans
    )


def _distance(words: MatchedWords, spans: list[Span]) -> int:
    """Return the characters between words and the nearest mention."""
    return min(
        words.start - end if end <= words.start else max(start - words.end, 0)
        for start, end in spans
    )
