"""Find partitions whose groups hold one row each (M5.08, review round 2).

A ranking within a group of one row cuts nothing: every row is first, so
"top 3 per order" would keep every row and still say it ranked them. The
top-N-per-group operator does not apply then.

The partition's group holds one row when the partition is the full primary
key of its table T, and every other table the rows depend on is reached
from T to-one: along a forward edge, from a table holding a foreign key to
the table it references, starting at T. Which tables the rows depend on:

* a plain candidate: every table of its outer FROM and JOIN lines. So
  "customer JOIN orders" by orders.id is one row per group (each order has
  one customer), and by customer.id is not (a customer has many orders);
* an aggregation: the tables of its GROUP BY columns only, since grouping
  folds the rows of the other tables. So "GROUP BY customer.country,
  customer.id" by customer.id is one row per group.

An aggregation grouped by the partition column alone is one row per group
too, whatever the column. Tables are told apart by the graph's edges, never
by their names in the question.
"""

from collections.abc import Iterable

from brutal_sql.candidates import Candidate
from brutal_sql.graph import EdgeType, Graph
from brutal_sql.runtime.operators.select_items import (
    QUALIFIED,
    OutputItem,
    split_select_items,
)
from brutal_sql.runtime.operators.sql_clauses import joined_tables

GROUP_BY = "GROUP BY "


def is_one_row_per_group(
    graph: Graph, candidate: Candidate, partition: OutputItem
) -> bool:
    """Return True if every group of partition holds exactly one row."""
    group_by = group_by_items(candidate.sql_template)
    if group_by == [partition.expression]:
        return True
    if not is_primary_key(graph, partition):
        return False
    if group_by:
        tables = {_table_of(item) for item in group_by}
    else:
        tables = joined_tables(candidate.sql_template)
    return tables <= reached_to_one(graph, partition.column.table, tables)


def group_by_items(sql: str) -> list[str]:
    """Return the expressions of the outer GROUP BY line, [] without one."""
    lines = [line for line in sql.split("\n") if line.startswith(GROUP_BY)]
    if not lines:
        return []
    return split_select_items(lines[0].removeprefix(GROUP_BY))


def is_primary_key(graph: Graph, item: OutputItem) -> bool:
    """Return True if item is the whole one-column primary key of its table."""
    keys = {node.name: tuple(node.primary_key) for node in graph.nodes}
    return keys.get(item.column.table) == (item.column.column,)


def reached_to_one(graph: Graph, start: str, tables: Iterable[str]) -> set[str]:
    """Return start and the tables of tables reached from it along forward edges.

    A forward edge goes from the table holding a foreign key to the table
    it references, so each row of start meets at most one row of each.
    """
    allowed = set(tables)
    nodes = {node.name: node for node in graph.nodes}
    reached, waiting = {start}, [start]
    while waiting:
        node = nodes.get(waiting.pop())
        for edge in node.edges if node else ():
            target = edge.target_table
            if edge.edge_type is EdgeType.FORWARD and target in allowed - reached:
                reached.add(target)
                waiting.append(target)
    return reached


def _table_of(expression: str) -> str | None:
    """Return the table alias of a plain "table"."column" expression, or None."""
    match = QUALIFIED.fullmatch(expression)
    return match.group(1).replace('""', '"') if match else None
