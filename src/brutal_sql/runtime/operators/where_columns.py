"""Choose the output column a WHERE value filters (M5.05).

A value fits an output column when:

* an enum label is one of that column's labels (Value.columns);
* a date range meets a column with role date;
* a number meets a column with role measure, or a COUNT or AGG aggregate.

Only the candidate's output columns are considered: a stray enum match on a
column the candidate does not show is ignored. When several columns fit, the
one whose name is nearest to the value in the question wins ("orders with
total amount more than 100" picks total_amount); a column the question does
not name comes after those it names, then output order decides.

When the question names another column of the graph nearer to the value
than any fitting output column ("total amount more than 7" on a candidate
that shows only a count of complaints), the value belongs to that column,
and no output column is chosen.

A count column of the graph (count_order_items) is also named by its bare
counted noun ("order items"), but only right after the value, with nothing
but spaces between: "more than 1 order items" names it, while "order items
over 5" and "total amount over 100 for orders" do not, since a noun
elsewhere says what is counted or filtered, not how many (ANT-118).
"""

import re
from collections.abc import Collection, Sequence

from brutal_sql.graph import ColumnRole, EntityAttribute, Graph, TableColumn
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.select_items import COUNT_PREFIX, OutputItem
from brutal_sql.runtime.value_model import Value, ValueKind
from brutal_sql.sentences.roles import readable_name

ENUM_COMPARISONS = (None, "=")
"""An enum label is only ever equal to a column; None means "=" too."""
KIND_ROLES = {ValueKind.NUMBER: ColumnRole.MEASURE, ValueKind.DATE: ColumnRole.DATE}
FAR = 10**9
"""The distance of a column the question does not name."""


def fits(item: OutputItem, value: Value) -> bool:
    """Return True if value can filter the output column item."""
    if value.kind is ValueKind.ENUM:
        return (
            not item.is_aggregate
            and item.column in value.columns
            and value.comparison in ENUM_COMPARISONS
        )
    if value.kind is ValueKind.DATE:
        return not item.is_aggregate and item.role is ColumnRole.DATE
    return item.role is ColumnRole.MEASURE


def choose_column(
    items: Sequence[OutputItem],
    value: Value,
    question: str | None = None,
    graph: Graph | None = None,
) -> OutputItem | None:
    """Return the output column the value filters, or None if none fits.

    question is the text the value came from; without it the first fitting
    column in output order is chosen. With graph and question, None is also
    returned when the question names a graph column the output lacks
    nearer to the value (named_elsewhere).
    """
    fitting = [item for item in items if fits(item, value)]
    if not fitting:
        return None
    ranked = [
        (nearest_mention(question, mention_names(item), value_span(value)), index, item)
        for index, item in enumerate(fitting)
    ]
    distance, _, best = min(ranked, key=lambda entry: (entry[0], entry[1]))
    shown = {item.column for item in fitting}
    if named_elsewhere(graph, shown, value, question, distance):
        return None
    return best


def named_elsewhere(
    graph: Graph | None,
    shown: Collection[TableColumn],
    value: Value,
    question: str | None,
    distance: int = FAR,
) -> bool:
    """Return True if the question names, nearer the value than distance, a
    graph column of the value's role other than the shown columns."""
    role = KIND_ROLES.get(value.kind)
    if graph is None or question is None or role is None:
        return False
    others = [
        _attribute_distance(question, attribute, value_span(value))
        for node in graph.nodes
        for attribute in node.attributes
        if attribute.role is role
        and TableColumn(node.name, attribute.name) not in shown
    ]
    return min(others, default=FAR) < distance


def mention_names(item: OutputItem) -> tuple[str, ...]:
    """Return the words a question may use to name the output column."""
    if item.is_aggregate and item.name.startswith(COUNT_PREFIX):
        return (item.words, readable_name(item.column.table))
    return (item.words, readable_name(item.column.column))


def value_span(value: Value) -> MatchedWords:
    """Return the value's words, widened to its comparison words if any."""
    words = value.words
    if value.comparison_words is None:
        return words
    start = min(words.start, value.comparison_words.start)
    end = max(words.end, value.comparison_words.end)
    return MatchedWords(words.text, start, end)


def _attribute_names(attribute: EntityAttribute) -> tuple[str, ...]:
    """Return the words a question may use to name a graph attribute."""
    return (readable_name(attribute.readable_name), readable_name(attribute.name))


def counted_noun(column: str) -> str | None:
    """Return the counted noun of a count column, or None for other columns.

    count_order_items gives "order items"; total_amount and a bare "count_"
    give None.
    """
    counted = column.removeprefix(COUNT_PREFIX)
    if counted == column or not counted:
        return None
    return readable_name(counted)


def _attribute_distance(
    question: str, attribute: EntityAttribute, words: MatchedWords
) -> int:
    """Return the gap from the value to the nearest mention of the attribute.

    A count attribute's bare counted noun counts only right after the value.
    """
    distance = nearest_mention(question, _attribute_names(attribute), words)
    return min(distance, counted_noun_distance(question, attribute.name, words))


def counted_noun_distance(question: str, column: str, words: MatchedWords) -> int:
    """Return the gap to the column's counted noun right after the value, or FAR.

    Only spaces may come between the value and the noun: "more than 1
    complaints" gives 1 for count_complaints, "over 100 and complaints" FAR.
    A column that is not a count column gives FAR.
    """
    noun = counted_noun(column)
    if noun is None:
        return FAR
    gaps = [
        match.start() - words.end
        for match in _name_pattern(noun).finditer(question)
        if match.start() >= words.end
        and not question[words.end : match.start()].strip()
    ]
    return min(gaps, default=FAR)


def nearest_mention(
    question: str | None, names: Sequence[str], words: MatchedWords
) -> int:
    """Return the gap from the value to the nearest mention of names, or FAR."""
    if question is None:
        return FAR
    distances = [
        _gap(match.span(), words)
        for name in names
        for match in _name_pattern(name).finditer(question)
    ]
    return min(distances, default=FAR)


def mention_spans(question: str, names: Sequence[str]) -> list[tuple[int, int]]:
    """Return the (start, end) of every whole-word mention of names, in order."""
    spans = {
        match.span()
        for name in names
        for match in _name_pattern(name).finditer(question)
    }
    return sorted(spans)


def _gap(span: tuple[int, int], words: MatchedWords) -> int:
    """Return the characters between a name's span and the value's words."""
    start, end = span
    if end <= words.start:
        return words.start - end
    return max(start - words.end, 0)


def _name_pattern(name: str) -> re.Pattern[str]:
    """Return a whole-word, case-insensitive pattern for a column's name."""
    parts = [re.escape(part) for part in name.split()]
    return re.compile(r"(?<!\w)" + r"[\s_]+".join(parts) + r"(?!\w)", re.IGNORECASE)
