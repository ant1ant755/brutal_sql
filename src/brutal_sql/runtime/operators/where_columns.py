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
but spaces (or a filler such as "total") between: "more than 1 order items"
names it, while "order items over 5" and "total amount over 100 for orders"
do not, since a noun elsewhere says what is counted or filtered, not how
many (ANT-118). "customers with orders more than 1" names count_orders too:
the group says whose orders are counted (where_nouns.py, ANT-123). Two count
columns with the same noun equally near the value tie, and neither is
chosen unless the question names exactly one of their groups.
"""

from collections.abc import Collection, Sequence

from brutal_sql.graph import ColumnRole, EntityAttribute, Graph, TableColumn
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.select_items import COUNT_PREFIX, OutputItem
from brutal_sql.runtime.operators.where_nouns import (
    FAR,
    counted_noun,
    counted_noun_distance,
    counts_a_table,
    group_frame_gap,
    is_money,
    name_pattern,
    resolves_tie,
)
from brutal_sql.runtime.value_model import Value, ValueKind
from brutal_sql.sentences.roles import readable_name

ENUM_COMPARISONS = (None, "=")
"""An enum label is only ever equal to a column; None means "=" too."""
KIND_ROLES = {ValueKind.NUMBER: ColumnRole.MEASURE, ValueKind.DATE: ColumnRole.DATE}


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
    nearer to the value (named_elsewhere), when a count column ties with
    another count column of the same noun (is_unresolved_tie), or when a
    table named right after the value says rows are counted and the column
    is no count ("more than 1 total orders"). A money value never filters a
    count (where_nouns.is_money).
    """
    money = is_money(question, value)
    fitting = [
        item
        for item in items
        if fits(item, value) and not (money and is_count_item(item))
    ]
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
    if is_unresolved_tie(graph, best.column, value, question, distance):
        return None
    return None if _counts_rows_instead(best, value, question, graph) else best


def is_count_item(item: OutputItem) -> bool:
    """Return True if the output column counts rows: a COUNT aggregate or a
    derived count column (count_orders)."""
    if item.is_aggregate and item.name.startswith(COUNT_PREFIX):
        return True
    return counted_noun(item.column.column) is not None


def _counts_rows_instead(
    item: OutputItem, value: Value, question: str | None, graph: Graph | None
) -> bool:
    """Return True if item is no count but a table named after a number
    says the number counts rows (where_nouns.counts_a_table). A date or an
    enum label before a table ("January 2026 orders", "shipped orders"),
    or money ("$7 orders", "7.50 orders"), never counts rows."""
    if graph is None or question is None or value.kind is not ValueKind.NUMBER:
        return False
    if is_count_item(item) or is_money(question, value):
        return False
    return counts_a_table(question, graph, value_span(value))


def named_elsewhere(
    graph: Graph | None,
    shown: Collection[TableColumn],
    value: Value,
    question: str | None,
    distance: int = FAR,
) -> bool:
    """Return True if the question names, nearer the value than distance, a
    graph column of the value's role other than the shown columns. A count
    column never claims a money value (where_nouns.is_money)."""
    role = KIND_ROLES.get(value.kind)
    if graph is None or question is None or role is None:
        return False
    money = is_money(question, value)
    others = [
        attribute_distance(question, graph, column, value_span(value))
        for column in _role_columns(graph, role)
        if column not in shown and not (money and counted_noun(column.column))
    ]
    return min(others, default=FAR) < distance


def measure_named_after(
    graph: Graph | None,
    shown: Collection[TableColumn],
    value: Value,
    question: str,
) -> bool:
    """Return True if the question names a graph measure other than the shown
    columns anywhere after the value ("... over 100 in total amount")."""
    if graph is None:
        return False
    names = [
        name
        for column in _role_columns(graph, ColumnRole.MEASURE)
        if column not in shown
        for name in _attribute_names(_attribute(graph, column))
    ]
    end = value_span(value).end
    return any(start >= end for start, _ in mention_spans(question, names))


def twin_columns(graph: Graph | None, column: TableColumn) -> set[TableColumn]:
    """Return column and every graph measure with the same column name
    (count_order_items by order and by product)."""
    if graph is None:
        return {column}
    measures = _role_columns(graph, ColumnRole.MEASURE)
    return {column, *(other for other in measures if other.column == column.column)}


def _role_columns(graph: Graph, role: ColumnRole) -> list[TableColumn]:
    """Return every graph column with the role."""
    return [
        TableColumn(node.name, attribute.name)
        for node in graph.nodes
        for attribute in node.attributes
        if attribute.role is role
    ]


def is_unresolved_tie(
    graph: Graph | None,
    column: TableColumn,
    value: Value,
    question: str | None,
    distance: int,
) -> bool:
    """Return True if another count column with column's counted noun is as
    near the value as distance, and the question does not resolve the tie
    (where_nouns.resolves_tie). Columns that are not count columns never
    tie, and neither does a column the question does not name (FAR).
    """
    if graph is None or question is None or distance >= FAR:
        return False
    if counted_noun(column.column) is None:
        return False
    tied = [
        other
        for other in _role_columns(graph, ColumnRole.MEASURE)
        if other != column
        and other.column == column.column
        and attribute_distance(question, graph, other, value_span(value)) == distance
    ]
    return bool(tied) and not resolves_tie(question, graph, column, tied)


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


def _attribute_names(attribute: EntityAttribute | None) -> tuple[str, ...]:
    """Return the words a question may use to name a graph attribute."""
    if attribute is None:
        return ()
    return (readable_name(attribute.readable_name), readable_name(attribute.name))


def attribute_distance(
    question: str, graph: Graph, column: TableColumn, words: MatchedWords
) -> int:
    """Return the gap from the value to the nearest mention of a graph column.

    A count column's bare counted noun counts only in the forms of
    where_nouns.py: right after the value, or in "<group> with <noun>"
    right before it. A column that is not in graph gives FAR.
    """
    attribute = _attribute(graph, column)
    if attribute is None:
        return FAR
    distance = nearest_mention(question, _attribute_names(attribute), words)
    return min(
        distance,
        counted_noun_distance(question, column.column, words),
        group_frame_gap(question, graph, column, words),
    )


def _attribute(graph: Graph, column: TableColumn) -> EntityAttribute | None:
    """Return the graph attribute of column, or None if graph lacks it."""
    for node in graph.nodes:
        for attribute in node.attributes:
            if node.name == column.table and attribute.name == column.column:
                return attribute
    return None


def nearest_mention(
    question: str | None, names: Sequence[str], words: MatchedWords
) -> int:
    """Return the gap from the value to the nearest mention of names, or FAR."""
    if question is None:
        return FAR
    distances = [
        _gap(match.span(), words)
        for name in names
        for match in name_pattern(name).finditer(question)
    ]
    return min(distances, default=FAR)


def mention_spans(question: str, names: Sequence[str]) -> list[tuple[int, int]]:
    """Return the (start, end) of every whole-word mention of names, in order."""
    spans = {
        match.span()
        for name in names
        for match in name_pattern(name).finditer(question)
    }
    return sorted(spans)


def _gap(span: tuple[int, int], words: MatchedWords) -> int:
    """Return the characters between a name's span and the value's words."""
    start, end = span
    if end <= words.start:
        return words.start - end
    return max(start - words.end, 0)
