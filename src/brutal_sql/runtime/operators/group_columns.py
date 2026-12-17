"""Which two output columns compare_group's form 2 compares (M5.10).

    "employee with salary greater than managers salary" on
        SELECT ..., "employee"."salary", "managers"."salary" FROM ...
    -> "employee"."salary" > "managers"."salary"

The graph keeps no SQL type, only the role it gives each column (a measure
is numeric, a date is a date or timestamp), so the role stands for the type:
only a measure with a measure, or a date with a date, is compared. Keys,
categories, text and aggregates never are.

The two columns must be the same column of the data:

* the same physical column through two aliases of one table, e.g. a
  self-referencing table and its mirror (managers.salary reads
  employee.salary); or
* columns with the same readable name in two tables the question names.

A column that is merely of the same role ("total amount greater than unit
price") is not compared: the role alone cannot tell they share a unit.

The question decides the sides: the right side's table and column are named
after the comparison words, the left side's column before them (and, for
two different tables, its table too). Only an unambiguous pair is chosen.
"""

from collections.abc import Sequence
from dataclasses import dataclass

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
    """Return the one pair of items the question compares, or None.

    words are the comparison words; question is the text they came from.
    None when the question is not a string, or no pair or several fit.
    """
    if not isinstance(question, str):
        return None
    before, after = question[: words.start], question[words.end :]
    pairs = [
        ColumnPair(left, right, readable_name(right.column.table))
        for left in items
        for right in items
        if is_named_pair(graph, left, right, before, after)
    ]
    return pairs[0] if len(pairs) == 1 else None


def is_named_pair(
    graph: Graph, left: OutputItem, right: OutputItem, before: str, after: str
) -> bool:
    """Return True if left and right are one column the question compares."""
    if not comparable_roles(left, right) or left.column.table == right.column.table:
        return False
    if not names(after, table_names(right.column.table)):
        return False
    if not (names(before, mention_names(left)) and names(after, mention_names(right))):
        return False
    same = physical_column(graph, left)
    if same is not None and same == physical_column(graph, right):
        return True
    return (
        left.words == right.words
        and physical_column(graph, right) is not None
        and names(before, table_names(left.column.table))
    )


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


def names(text: str, words: Sequence[str]) -> bool:
    """Return True if text names any of words as whole words."""
    return bool(mention_spans(text, list(words)))
