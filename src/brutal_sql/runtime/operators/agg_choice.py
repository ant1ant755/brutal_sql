"""Choose each AGG slot's function from the question's hints (M5.06).

Each agg_fill hint (M5.02) names a function (SUM, AVG, MIN or MAX) and the
words that gave it. A slot takes the function whose words sit nearest to the
slot's column name in the question:

    "average price and total quantity" -> AVG on price, SUM on quantity

A hint directly before the column's name ("average total amount", only "of"
or "the" between) wins over a nearer one, so the "total" inside the name
"total amount" counts only when nothing qualifies the name. A slot whose
column the question does not name takes the hints no named slot took; if
they give one function it is used, otherwise the slot is expanded to all
four functions, and re-scoring (M5.15) picks one.

A superlative ("the most", "highest") gives MAX or MIN together with an
order_limit hint on the same words. When it is not directly before the
slot's column and each row is an entity (a customer, a country), it ranks
the rows rather than naming a column value: "which customer spent the most"
is SUM, sorted descending, first row. The slot then takes SUM and passes the
order_limit hint on (M5.07), with the slot's output column to sort by.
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
class SlotChoice:
    """The functions one AGG slot is tried with, and an ordering to pass on.

    functions has one entry for a chosen slot and four for an expanded one.
    order_hint is the order_limit hint a superlative passed on, or None.
    """

    slot_id: str
    functions: tuple[str, ...]
    order_hint: Hint | None = None

    @property
    def is_expanded(self) -> bool:
        """True when the slot is tried with every function."""
        return len(self.functions) > 1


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
    superlative ranks the rows rather than picking MAX or MIN. Raises
    OperatorError as agg_hint_words does.
    """
    text = question or ""
    words = agg_hint_words(hints)
    spans = {slot.slot_id: mention_spans(text, slot.names) for slot in slots}
    picked = {
        slot_id: _nearest(found, words, text)
        for slot_id, found in spans.items()
        if found and words
    }
    free = [word for word in words if word not in picked.values()]
    return tuple(
        _slot_choice(slot, spans[slot.slot_id], picked, free, text, ranks_rows)
        for slot in slots
    )


def _slot_choice(
    slot: AggSlotColumn,
    spans: list[Span],
    picked: dict[str, AggHintWord],
    free: list[AggHintWord],
    question: str,
    ranks_rows: bool,
) -> SlotChoice:
    """Return one slot's choice: from its nearest hint, or from the free ones."""
    if spans:
        word = picked.get(slot.slot_id)
        if word is None:
            return SlotChoice(slot.slot_id, EXPANDED)
        ranks = ranks_rows and not _is_directly_before(word.words, spans, question)
        return _resolved(slot, word, ranks)
    resolved = [_resolved(slot, word, ranks_rows) for word in free]
    if len({choice.functions for choice in resolved}) != 1:
        return SlotChoice(slot.slot_id, EXPANDED)
    return next((choice for choice in resolved if choice.order_hint), resolved[0])


def _resolved(slot: AggSlotColumn, word: AggHintWord, ranks: bool) -> SlotChoice:
    """Return the slot's choice for one hint word.

    With ranks, a superlative with an ordering gives SUM and passes the
    ordering on; otherwise the word's own function is used.
    """
    if ranks and word.function in RANKING_FUNCTIONS and word.order_hint is not None:
        return SlotChoice(slot.slot_id, ("SUM",), _sort_by(word.order_hint, slot))
    return SlotChoice(slot.slot_id, (word.function,))


def _sort_by(hint: Hint, slot: AggSlotColumn) -> Hint:
    """Return the order_limit hint with the slot's output column to sort by."""
    parameters = dict(hint.parameters)
    if slot.output_column is not None:
        parameters["sort_column"] = slot.output_column
    return Hint(hint.operator, MappingProxyType(parameters), hint.words, hint.rule)


def _nearest(spans: list[Span], words: list[AggHintWord], question: str) -> AggHintWord:
    """Return the hint word for a named column (module docstring)."""
    direct = [
        word for word in words if _is_directly_before(word.words, spans, question)
    ]
    return min(
        direct or words,
        key=lambda word: (_distance(word.words, spans), word.words.start),
    )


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
