"""Tie-breaks and group checks of the top-N-per-group operator (ANT-130).

* tie_break_keys: ROW_NUMBER picks one of two rows tied on the sort column
  arbitrarily, so the ranking is ordered further by the primary key of
  every table whose whole key the candidate selects ("orders"."id"), each
  ASC. With no whole key in the SELECT, every other SELECT expression is
  used instead: two rows equal on all of them look the same in the answer.
  RANK takes no tie-break, as tied rows are all kept.
* partition_may_be_null: a NULL partition makes one group of the rows that
  have no group ("complaints with no order"). The partition can be NULL
  when its table is on the nullable side of a LEFT JOIN, or when it is a
  nullable foreign key that no inner JOIN of the candidate follows. The
  operator does not apply then.
* sorts_by_group_column: "last 2 complaints per order" sorted by the
  order's date sorts by a value every row of a group shares, so the
  ranking picks arbitrary rows. When the sort column is a column of the
  table the partition key points to, the operator does not apply.
"""

from brutal_sql.graph import Edge, EdgeType, EntityNode, Graph
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.sql_clauses import left_joined_tables

INNER_JOIN = "JOIN "


def tie_break_keys(
    graph: Graph, items: tuple[OutputItem, ...], used: tuple[OutputItem, ...]
) -> tuple[str, ...]:
    """Return the expressions that order rows tied on the sort column.

    used are the partition and sort items, never repeated. The primary key
    expressions of every table whose whole key is among items come first,
    in SELECT order; without any, every other item's expression.
    """
    taken = {item.expression for item in used}
    rest = [item for item in items if item.expression not in taken]
    keys = [item.expression for item in rest if _is_whole_key_item(graph, item, items)]
    return tuple(keys) if keys else tuple(item.expression for item in rest)


def partition_may_be_null(graph: Graph, sql: str, partition: OutputItem) -> bool:
    """Return True if the partition column can be NULL in the candidate's
    rows: its table is LEFT-joined, or it is a nullable foreign key that no
    inner JOIN line of sql follows."""
    if partition.column.table in left_joined_tables(sql):
        return True
    edge = _forward_edge(graph, partition)
    if edge is None or not edge.nullable:
        return False
    return not any(
        line.startswith(INNER_JOIN) and partition.expression in line
        for line in sql.split("\n")
    )


def sorts_by_group_column(
    graph: Graph, partition: OutputItem, sort: OutputItem
) -> bool:
    """Return True if sort is a column of the table the partition foreign
    key points to, a value shared by every row of a group."""
    edge = _forward_edge(graph, partition)
    return edge is not None and sort.column.table == edge.target_table


def _forward_edge(graph: Graph, item: OutputItem) -> Edge | None:
    """Return the one-column foreign key edge from item's column, or None."""
    node = _node(graph, item.column.table)
    if node is None:
        return None
    return next(
        (
            edge
            for edge in node.edges
            if edge.edge_type is EdgeType.FORWARD
            and not edge.extra_column_pairs
            and edge.source_field == item.column.column
        ),
        None,
    )


def _is_whole_key_item(
    graph: Graph, item: OutputItem, items: tuple[OutputItem, ...]
) -> bool:
    """Return True if item is a primary key column of its table and every
    column of that key is among items."""
    node = _node(graph, item.column.table)
    if item.is_aggregate or node is None or not node.primary_key:
        return False
    selected = {
        other.column.column
        for other in items
        if other.column.table == item.column.table and not other.is_aggregate
    }
    return item.column.column in node.primary_key and set(node.primary_key) <= selected


def _node(graph: Graph, table: str) -> EntityNode | None:
    """Return the real table node named table (no mirror or derived node)."""
    return next(
        (
            node
            for node in graph.nodes
            if node.name == table
            and node.mirror_of is None
            and node.derived_from is None
        ),
        None,
    )
