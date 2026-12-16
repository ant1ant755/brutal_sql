"""Choose the output column a top-N-per-group ranks within (M5.08).

The "each / per / for every" hint gives a partition word, e.g. "customer" in
"latest 2 orders per customer". The word is matched against the candidate's
output columns only, never written into SQL: the operator partitions by the
chosen column's own SELECT expression.

A trailing plural is dropped first ("customers" -> "customer", "categories"
-> "category"). Then the first rule that matches wins:

1. a column whose name is the word: products.category for "per category";
2. a key column named "<word>_id": orders.customer_id for "per customer";
3. the primary key of a table named after the word: customer.id.

Within a rule, output order decides. COUNT and AGG columns are never a
partition. No match means there is no partition column, and the operator
does not apply.

A partition with only one row in each group ranks nothing: every row is
first, so "top 3 per category" would cut no rows yet still say it did.
is_one_row_per_group finds the two cases the SQL shows: an aggregation
grouped by the partition alone, and the primary key of the only table of a
plain candidate.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, Graph
from brutal_sql.runtime.operators.select_items import (
    OutputItem,
    output_items,
    split_select_items,
)
from brutal_sql.sentences.roles import readable_name

KEY_SUFFIX = "_id"
GROUP_BY = "GROUP BY "
JOIN_LINE = re.compile(r"[A-Z ]*JOIN ")


@dataclass(frozen=True)
class PartitionColumn:
    """The output column to rank within, and the schema words that name it.

    words is the table or column name that matched, as words, e.g.
    "customer": it comes from the schema, so a sentence never carries the
    question's own text.
    """

    item: OutputItem
    words: str


def singular(word: str) -> str:
    """Return word in lower case without a trailing plural.

    "categories" -> "category", "customers" -> "customer"; a word ending in
    "ss" or "us" ("address", "status") is kept.
    """
    lowered = word.strip().lower()
    if lowered.endswith("ies") and len(lowered) > 3:
        return lowered[:-3] + "y"
    if lowered.endswith("s") and not lowered.endswith(("ss", "us")):
        return lowered[:-1] if len(lowered) > 1 else lowered
    return lowered


def choose_partition(
    graph: Graph, candidate: Candidate, partition: str
) -> PartitionColumn | None:
    """Return the output column the partition word names, or None if none does.

    Returns None for a blank or non-string word.
    """
    if not isinstance(partition, str) or not partition.strip():
        return None
    word = singular(partition)
    items = [item for item in output_items(graph, candidate) if not item.is_aggregate]
    for rule in _rules(graph):
        for item in items:
            name = rule(item)
            if name is not None and singular(readable_name(name)) == word:
                return PartitionColumn(item, readable_name(name))
    return None


def _rules(graph: Graph) -> list[Callable[[OutputItem], str | None]]:
    """Return the matching rules, in the order they are tried.

    Each rule gives the schema name an output column answers to, or None.
    """
    keys = {node.name: tuple(node.primary_key) for node in graph.nodes}

    def table_of_primary_key(item: OutputItem) -> str | None:
        table = item.column.table
        return table if keys.get(table) == (item.column.column,) else None

    return [_column_name, _foreign_key_name, table_of_primary_key]


def _column_name(item: OutputItem) -> str | None:
    """Return the column's own name."""
    return item.column.column


def _foreign_key_name(item: OutputItem) -> str | None:
    """Return "customer" for a key column named "customer_id", else None."""
    column = item.column.column
    if item.role is not ColumnRole.KEY or not column.lower().endswith(KEY_SUFFIX):
        return None
    return column[: -len(KEY_SUFFIX)] or None


def is_one_row_per_group(
    graph: Graph, candidate: Candidate, partition: OutputItem
) -> bool:
    """Return True if every group of partition holds exactly one row.

    That is an aggregation whose GROUP BY is the partition alone, or a
    plain candidate with no JOIN partitioned by its table's primary key.
    """
    lines = candidate.sql_template.split("\n")
    group_by = [line for line in lines if line.startswith(GROUP_BY)]
    if group_by:
        columns = split_select_items(group_by[0].removeprefix(GROUP_BY))
        return columns == [partition.expression]
    if any(JOIN_LINE.match(line) for line in lines):
        return False
    keys = {node.name: tuple(node.primary_key) for node in graph.nodes}
    return keys.get(partition.column.table) == (partition.column.column,)
