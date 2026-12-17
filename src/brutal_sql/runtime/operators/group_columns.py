"""Which two output columns compare_group's form 2 compares (M5.10).

    "employee with salary greater than managers salary" on
        SELECT ..., "employee"."salary", "managers"."salary" FROM ...
    -> "employee"."salary" > "managers"."salary"

The graph keeps no SQL type, only the role it gives each column (a measure
is numeric, a date is a date or timestamp), so the role stands for the type:
only a measure with a measure, or a date with a date, is compared. Keys,
categories, text and aggregates never are.

Both columns read a physical table (a mirror reads the table it copies; a
derived node's summary column never qualifies), and they lie:

* across two aliases of one physical table, e.g. a self-referencing table
  and its mirror (employee.salary against managers.salary, or managers.bonus);
  or
* across two tables the question names ("orders with total amount greater
  than products unit price").

The question decides the sides: the right side's table and column are named
after the comparison words, the left side's column before them (and, for
two different physical tables, its table too). Among several such pairs,
the columns named nearest the comparison words win; a tie chooses nothing.
"""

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
    When several pairs fit, the one whose columns are named nearest the
    words wins. None when the question is not a string, no pair fits, or
    two pairs are named equally near.
    """
    if not isinstance(question, str):
        return None
    before, after = question[: words.start], question[words.end :]
    ranked = sorted(
        (_gaps(left, right, before, after), index, left, right)
        for index, (left, right) in enumerate(product(items, items))
        if _is_named_pair(graph, left, right, before, after)
    )
    if not ranked or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    _, _, left, right = ranked[0]
    return ColumnPair(left, right, readable_name(right.column.table))


def _gaps(
    left: OutputItem, right: OutputItem, before: str, after: str
) -> tuple[int, int]:
    """Return how far left's last mention ends before the comparison words and
    right's first mention starts after them, in characters."""
    left_end = max(end for _, end in mention_spans(before, mention_names(left)))
    right_start = min(start for start, _ in mention_spans(after, mention_names(right)))
    return len(before) - left_end, right_start


def _is_named_pair(
    graph: Graph, left: OutputItem, right: OutputItem, before: str, after: str
) -> bool:
    """Return True if the question compares left (before) with right (after)."""
    if not comparable_roles(left, right) or left.column.table == right.column.table:
        return False
    if not _names(after, table_names(right.column.table)):
        return False
    if not _names(before, mention_names(left)):
        return False
    if not _names(after, mention_names(right)):
        return False
    left_column = physical_column(graph, left)
    right_column = physical_column(graph, right)
    if left_column is None or right_column is None:
        return False
    if left_column.table == right_column.table:
        return True
    return _names(before, table_names(left.column.table))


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
