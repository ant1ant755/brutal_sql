"""What the question's words tell the window operator (M5.12).

These helpers read the question only to choose among the candidate's own
columns and the graph's tables; no word of the question reaches the SQL.

* kind_words: the words of a window hint that say "previous", "since last",
  "running total" or "cumulative";
* table_named_after: the table the question names right after them
  ("previous order" -> orders), so "time since previous complaint" never
  measures the gaps between orders;
* speaks_of_time: "days", "time", "gap" ... outside the hint's own words,
  so "time since previous order" is a date gap and "change in total amount
  since previous order" a measure's change;
* measure_by_one_word: "running total of order amount" names total_amount
  by "amount", a word only that graph measure has;
* is_window_filter: a number that belongs to the window value, "more than
  30 days since previous order" or "running total ... is more than 10";
* possessive_window_hint: "the customer's previous order" partitions by
  customer, which read_hints does not see ("each order" is not a group).
"""

import re
from collections.abc import Sequence
from types import MappingProxyType

from brutal_sql.graph import ColumnRole, Graph, TableColumn
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.where_columns import mention_names, mention_spans
from brutal_sql.runtime.value_model import COMPARISONS, Value, ValueKind
from brutal_sql.sentences.roles import readable_name

WINDOW = "window"
KIND_WORDING = re.compile(
    r"(?<!\w)(previous|since last|running total|cumulative)(?!\w)", re.IGNORECASE
)
TIME_WORDING = re.compile(
    r"(?<!\w)(days?|time|gaps?|how long|elapsed|interval)(?!\w)", re.IGNORECASE
)
DAYS_AFTER = re.compile(r"\s*days?(?!\w)", re.IGNORECASE)
WORD = re.compile(r"[a-z]+")
POSSESSIVE_RULE = "possessive_previous"
POSSESSIVE_PREVIOUS = re.compile(
    r"(?<!\w)(?:the|their|that|its)\s+([a-z_]+?)(?:'s|s'|’s)\s+"
    r"(?:previous|last)(?!\w)",
    re.IGNORECASE,
)
"""'the customer's previous order': the partition word."""


def kind_words(hint: Hint) -> MatchedWords | None:
    """Return the hint's words that name the window kind, or None.

    A possessive hint's one span ends with its kind word ("the customer's
    last"), so that span is returned whole.
    """
    if hint.rule == POSSESSIVE_RULE and hint.words:
        return hint.words[0]
    return next((w for w in hint.words if KIND_WORDING.search(w.text)), None)


def blank_words(question: str, words: Sequence[MatchedWords]) -> str:
    """Return question with each of words replaced by spaces, same length."""
    for matched in words:
        gap = " " * (matched.end - matched.start)
        question = question[: matched.start] + gap + question[matched.end :]
    return question


def speaks_of_time(question: str, hint: Hint) -> bool:
    """Return True if the question speaks of time outside the hint's words."""
    return TIME_WORDING.search(blank_words(question, hint.words)) is not None


def table_named_after(graph: Graph, question: str, end: int) -> str | None:
    """Return the graph table named right after question[:end], or None.

    "previous order items" names order_items rather than orders: the
    longest name wins. Plural and singular names both count.
    """
    rest = question[end:].lstrip().lower()
    found = [
        (len(name), node.name)
        for node in graph.nodes
        for name in table_names(node.name)
        if re.match(re.escape(name) + r"(?!\w)", rest)
    ]
    return max(found)[1] if found else None


def table_names(table: str) -> tuple[str, ...]:
    """Return a table's readable name and its singular: "order items",
    "order item"."""
    words = readable_name(table).lower().split()
    single = " ".join(words[:-1] + [singular(words[-1])])
    return tuple(dict.fromkeys((" ".join(words), single)))


def measure_by_one_word(
    graph: Graph, measures: Sequence[OutputItem], text: str
) -> OutputItem | None:
    """Return the one measure of measures the text names by a word of its name.

    A word counts only when exactly one graph measure has it ("amount" for
    total_amount, never "total" when two measures hold it), and all such
    words of text must point at the same measure.
    """
    named = one_word_measures(graph, text)
    if len(named) != 1:
        return None
    return next((item for item in measures if item.column in named), None)


def names_a_measure(graph: Graph, text: str) -> bool:
    """Return True if text names any graph measure, in full or by a word
    only that measure has."""
    full = [name for _, names in _measures(graph) for name in names]
    return bool(mention_spans(text, full) or one_word_measures(graph, text))


def one_word_measures(graph: Graph, text: str) -> set[TableColumn]:
    """Return the graph measures text names by a word no other measure has."""
    owners: dict[str, set[TableColumn]] = {}
    for column, names in _measures(graph):
        for word in {word for name in names for word in WORD.findall(name)}:
            owners.setdefault(word, set()).add(column)
    return {
        column
        for word in WORD.findall(text.lower())
        if len(owners.get(word, ())) == 1
        for column in owners[word]
    }


def _measures(graph: Graph) -> list[tuple[TableColumn, tuple[str, ...]]]:
    """Return each physical graph measure with its lower-case readable names.

    Mirror and derived nodes are skipped: they repeat a table's measures.
    """
    return [
        (
            TableColumn(node.name, attribute.name),
            (
                readable_name(attribute.name).lower(),
                readable_name(attribute.readable_name).lower(),
            ),
        )
        for node in graph.nodes
        if node.mirror_of is None and node.derived_from is None
        for attribute in node.attributes
        if attribute.role is ColumnRole.MEASURE
    ]


def is_window_filter(
    graph: Graph, question: str, value: Value, hint: Hint, target: OutputItem
) -> bool:
    """Return True if value filters the window value of target.

    A date gap takes a number followed by "day" or "days". A measure's
    change or running total takes a number after the window words, with no
    other graph measure or date named between them. The value needs a
    comparison ("more than 30 days"); a number with none is not a filter.
    """
    if value.kind is not ValueKind.NUMBER or value.comparison not in COMPARISONS:
        return False
    in_days = DAYS_AFTER.match(question, value.words.end) is not None
    if target.role is ColumnRole.DATE:
        return in_days
    kind = kind_words(hint)
    if in_days or kind is None or value.words.start < kind.end:
        return False
    between = question[kind.end : value.words.start]
    return not mention_spans(between, _other_names(graph, target))


def _other_names(graph: Graph, target: OutputItem) -> list[str]:
    """Return the names of graph measures and dates other than target's."""
    own = set(mention_names(target))
    return sorted(
        {
            name
            for node in graph.nodes
            for attribute in node.attributes
            if attribute.role in (ColumnRole.MEASURE, ColumnRole.DATE)
            and TableColumn(node.name, attribute.name) != target.column
            for name in (
                readable_name(attribute.readable_name),
                readable_name(attribute.name),
            )
        }
        - own
    )


def possessive_window_hint(question: object) -> Hint | None:
    """Return a "previous" window hint for "the X's previous ...".

    "days between each order and the customer's previous order" gives kind
    previous with partition "customer", and the matched words. The word is
    only matched against the candidate's columns later. None when question
    is not a string or has no such phrase.
    """
    if not isinstance(question, str):
        return None
    match = POSSESSIVE_PREVIOUS.search(question)
    if match is None:
        return None
    parameters = MappingProxyType({"kind": "previous", "partition": match.group(1)})
    words = (MatchedWords(match.group(0), match.start(), match.end()),)
    return Hint(WINDOW, parameters, words, POSSESSIVE_RULE)
