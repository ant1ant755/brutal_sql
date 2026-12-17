"""Which measure compare_overall compares, and when MAX / MIN fit (M5.09).

The measure is the hint's column, else the output measure the question
names nearest the hint. For an average only, a question that names no
output measure in full still reaches the only measure in the output when
it names a word of that measure's own column name ("orders above the
average amount" reaches orders.total_amount by "amount"), but never an
unrelated one: "order items above the average amount" is not quantity, and
naming the table alone is not enough. A question that speaks of a count
("number of orders") never falls back.

"The highest / lowest" compares with MAX or MIN over the whole table, which
is right only when the candidate keeps every row of the column's table:
no outer WHERE (a filter, a semi- or anti-join) and every inner-joined
table reached from it along a required foreign key. Otherwise the table's
extreme row may be missing from the candidate and nothing would match, so
the operator does not apply, and ORDER BY / LIMIT (M5.07) answers it.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EdgeType, Graph, TableColumn
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators.order_columns import nearest_item, words_span
from brutal_sql.runtime.operators.overall_value import AVERAGE
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import joined_tables, left_joined_tables
from brutal_sql.runtime.operators.where_columns import (
    FAR,
    mention_names,
    mention_spans,
    nearest_mention,
)
from brutal_sql.sentences.roles import readable_name

FILTER_CLAUSES = ("WHERE ", "HAVING ")


@dataclass(frozen=True)
class CompareRequest:
    """What a compare_overall hint asks for, checked against the allowlist."""

    hint: Hint
    comparison: str
    function: str
    column: str | None
    question: str | None


def choose_measure(
    graph: Graph, measures: Sequence[OutputItem], request: CompareRequest
) -> OutputItem | None:
    """Return the measure to compare, or None if none fits.

    The hint's column if given; else the measure named nearest the hint;
    else, for an average only, the only measure if fallback_fits. None when
    another graph measure is named nearer.
    """
    if request.column is not None:
        return next((item for item in measures if item.name == request.column), None)
    words, question = request.hint.words, request.question
    best = nearest_item(measures, words, question, named_only=True)
    distance = FAR
    if best is not None:
        distance = nearest_mention(question, mention_names(best), words_span(words))
    elif len(measures) == 1 and fallback_fits(graph, measures[0], request):
        best = measures[0]
    if best is None or named_nearer(graph, measures, words, question, distance):
        return None
    return best


def fallback_fits(graph: Graph, item: OutputItem, request: CompareRequest) -> bool:
    """Return True if an average may compare item, which the question does
    not name in full: it names a word of item's own column name ("amount"
    for total_amount), and no count of a table. Naming the table alone is
    not enough: "order items above the average amount" is not quantity."""
    question = request.question or ""
    if request.function != AVERAGE:
        return False
    counts = [f"number of {readable_name(node.name)}" for node in graph.nodes]
    if mention_spans(question, counts):
        return False
    words = {*readable_name(item.column.column).split(), *item.words.split()}
    return bool(mention_spans(question, sorted(words)))


def named_nearer(
    graph: Graph,
    measures: Sequence[OutputItem],
    hint_words: Sequence[MatchedWords],
    question: str | None,
    distance: int,
) -> bool:
    """Return True if the question names another graph measure nearer the hint.

    Measures with the same name as one of measures (a mirror's copy) do
    not count. With distance FAR, any mention of another measure counts.
    """
    shown = {item.column for item in measures}
    own = {name for item in measures for name in mention_names(item)}
    span = words_span(hint_words)
    distances = [
        nearest_mention(question, names, span)
        for names in other_measure_names(graph, shown, own)
    ]
    return min(distances, default=FAR) < distance


def other_measure_names(
    graph: Graph, shown: set[TableColumn], own: set[str]
) -> list[tuple[str, ...]]:
    """Return the names of each graph measure not in shown, without own names."""
    found = []
    for node in graph.nodes:
        for attribute in node.attributes:
            column = TableColumn(node.name, attribute.name)
            if attribute.role is not ColumnRole.MEASURE or column in shown:
                continue
            names = {
                readable_name(attribute.readable_name),
                readable_name(attribute.name),
            }
            if names - own:
                found.append(tuple(sorted(names - own)))
    return found


def keeps_every_row(graph: Graph, candidate: Candidate, table: str) -> bool:
    """Return True if the candidate keeps every row of table.

    False with an outer WHERE or HAVING line, or an inner-joined table not
    reached from table along required (NOT NULL) foreign keys.
    """
    sql = candidate.sql_template
    if any(line.startswith(FILTER_CLAUSES) for line in sql.split("\n")):
        return False
    inner = joined_tables(sql) - left_joined_tables(sql)
    return inner <= reached_by_required_keys(graph, table, inner)


def reached_by_required_keys(graph: Graph, start: str, tables: set[str]) -> set[str]:
    """Return start and the tables reached from it along NOT NULL forward edges.

    Each row of start meets exactly one row of each such table, so an inner
    join to it drops no row of start. Known limit: only the tables are
    checked, not the edge a JOIN uses; two foreign keys between the same
    two tables, one NOT NULL and one nullable, are taken as NOT NULL.
    """
    nodes = {node.name: node for node in graph.nodes}
    reached, waiting = {start}, [start]
    while waiting:
        node = nodes.get(waiting.pop())
        for edge in node.edges if node else ():
            target = edge.target_table
            if edge.edge_type is not EdgeType.FORWARD or edge.nullable:
                continue
            if target in tables - reached:
                reached.add(target)
                waiting.append(target)
    return reached
