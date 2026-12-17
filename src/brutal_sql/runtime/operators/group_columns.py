"""Which two output columns compare_group's form 2 compares (M5.10).

    "employee with salary greater than managers salary" on
        SELECT ..., "employee"."salary", "managers"."salary" FROM ...
    -> "employee"."salary" > "managers"."salary"

The graph keeps no SQL type, only the role it gives each column (a measure
is numeric, a date is a date or timestamp), so the role stands for the type:
only a measure with a measure, or a date with a date, is compared. Keys,
categories, text and aggregates never are.

The two columns are the same kind of value: the same role and the same
readable name (salary with salary), so their units cannot differ. Each
reads a physical table (a mirror reads the table it copies; a derived
node's summary column never qualifies), and they lie:

* across two aliases of one physical table, e.g. a self-referencing table
  and its mirror (employee.salary against managers.salary); or
* across two tables the question names ("order items with unit price
  greater than products unit price").

The question decides the sides: the right side's table and column are named
after the comparison words, the left side's column before them (and, for
two different physical tables, its table too). Among several such pairs,
the columns named nearest the comparison words win; a tie chooses nothing.
An aggregate word between the comparison and the right column ("greater
than the average products unit price") means an aggregate, not a row's
value, so nothing is chosen.

When the question names no column at all ("employees earning more than
their manager"), the pair is still chosen if it is the output's only pair
of one physical column through two aliases, and both tables are named on
their sides (unnamed_pair).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product

from brutal_sql.graph import ColumnRole, Graph, TableColumn
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators.partition_columns import singular
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.where_columns import mention_names, mention_spans
from brutal_sql.sentences.roles import readable_name

COMPARABLE_ROLES = (ColumnRole.MEASURE, ColumnRole.DATE)
AGGREGATE_WORDS = re.compile(
    r"(?<!\w)(average|avg|mean|median|total|sum|max|maximum|min|minimum|count"
    r"|number|highest|lowest|most|least|top|bottom)(?!\w)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ColumnPair:
    """The left and right output columns of a form 2 comparison.

    right_table is the schema words of the right column's table, e.g.
    "managers", so a sentence never carries the question's own text.
    """

    left: OutputItem
    right: OutputItem
    right_table: str


def choose_column_pair(
    graph: Graph, items: Sequence[OutputItem], words: MatchedWords, question: object
) -> ColumnPair | None:
    """Return the pair of items the question compares, or None.

    words are the comparison words; question is the text they came from.
    When several named pairs fit, the one named nearest the words wins; when
    none is named, unnamed_pair may still find one. None when the question
    is not a string, nothing fits, or two pairs are named equally near.
    """
    if not isinstance(question, str):
        return None
    before, after = question[: words.start], question[words.end :]
    ranked = sorted(
        (_gaps(left, right, before, after), index, left, right)
        for index, (left, right) in enumerate(product(items, items))
        if _is_named_pair(graph, left, right, before, after)
    )
    if not ranked:
        return unnamed_pair(graph, items, before, after)
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return None
    _, _, left, right = ranked[0]
    return ColumnPair(left, right, readable_name(right.column.table))


def unnamed_pair(
    graph: Graph, items: Sequence[OutputItem], before: str, after: str
) -> ColumnPair | None:
    """Return the pair when the question names no column but both aliases.

    "employees earning more than their manager": the only comparable pair
    of the output is one physical column through two aliases, the left
    table is named before the comparison and the right one after it, and
    the question names no column of the graph at all. Otherwise None.
    """
    if names_a_column(graph, f"{before} {after}"):
        return None
    pairs = [
        (left, right)
        for left, right in product(items, items)
        if _same_column_of_aliases(graph, left, right)
        and _names(before, table_names(left.column.table))
        and _names(after, table_names(right.column.table))
    ]
    if len(pairs) != 1 or has_aggregate_words(after):
        return None
    left, right = pairs[0]
    return ColumnPair(left, right, readable_name(right.column.table))


def _gaps(
    left: OutputItem, right: OutputItem, before: str, after: str
) -> tuple[int, int]:
    """Return how far left's last mention ends before the comparison words and
    right's first mention starts after them, in characters."""
    left_end = max(end for _, end in mention_spans(before, mention_names(left)))
    return len(before) - left_end, _first_mention(after, right)


def _first_mention(text: str, item: OutputItem) -> int:
    """Return where text first names item; len(text) when it does not."""
    spans = mention_spans(text, mention_names(item))
    return spans[0][0] if spans else len(text)


def _is_named_pair(
    graph: Graph, left: OutputItem, right: OutputItem, before: str, after: str
) -> bool:
    """Return True if the question compares left (before) with right (after)."""
    if not _is_same_named_column(graph, left, right):
        return False
    if not _names(after, table_names(right.column.table)):
        return False
    if not _names(before, mention_names(left)):
        return False
    right_start = _first_mention(after, right)
    if right_start == len(after) or has_aggregate_words(after[:right_start]):
        return False
    if physical_column(graph, left).table == physical_column(graph, right).table:
        return True
    return _names(before, table_names(left.column.table))


def _is_same_named_column(graph: Graph, left: OutputItem, right: OutputItem) -> bool:
    """Return True for two columns of one role and readable name, on two
    tables, each reading a physical table."""
    if not comparable_roles(left, right) or left.column.table == right.column.table:
        return False
    if left.words != right.words:
        return False
    return None not in (physical_column(graph, left), physical_column(graph, right))


def _same_column_of_aliases(graph: Graph, left: OutputItem, right: OutputItem) -> bool:
    """Return True if left and right are one physical column of two aliases."""
    if not _is_same_named_column(graph, left, right):
        return False
    return physical_column(graph, left) == physical_column(graph, right)


def names_a_column(graph: Graph, text: str) -> bool:
    """Return True if text names any column of the graph, by either name."""
    words = {
        readable_name(name)
        for node in graph.nodes
        for attribute in node.attributes
        for name in (attribute.name, attribute.readable_name)
    }
    return _names(text, sorted(words))


def has_aggregate_words(text: str) -> bool:
    """Return True if text speaks of an aggregate ("average", "total", ...).

    "greater than the average products unit price" compares with an
    average, not with each row's unit price, so form 2 does not apply.
    """
    return bool(AGGREGATE_WORDS.search(text))


def comparable_roles(left: OutputItem, right: OutputItem) -> bool:
    """Return True for two plain columns of the same measure or date role."""
    if left.is_aggregate or right.is_aggregate:
        return False
    return left.role is right.role and left.role in COMPARABLE_ROLES


def physical_column(graph: Graph, item: OutputItem) -> TableColumn | None:
    """Return the table column item reads in the database, or None.

    A mirror's column gives the physical table's column it copies. A
    derived node's column (a summary), or a table the graph lacks, gives None.
    """
    node = next((n for n in graph.nodes if n.name == item.column.table), None)
    if node is None or node.derived_from is not None:
        return None
    if node.mirror_of is None:
        return item.column
    mapping = dict(node.mirror_of.column_mapping)
    physical = mapping.get(item.column.column)
    if physical is None:
        return None
    return TableColumn(node.mirror_of.physical_table, physical)


def table_names(table: str) -> tuple[str, ...]:
    """Return the words a question may use for table, singular and plural.

    "managers" -> ("manager", "managers"); "employee" -> ("employee",
    "employees").
    """
    one = singular(readable_name(table))
    return tuple(sorted({readable_name(table).lower(), one, f"{one}s"}))


def _names(text: str, words: Sequence[str]) -> bool:
    """Return True if text names any of words as whole words."""
    return bool(mention_spans(text, list(words)))
