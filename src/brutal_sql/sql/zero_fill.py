"""Zero-filled counts: a derived node's COUNT joined with LEFT reads 0, not NULL.

"Order count for every customer, including those with none" is
customer LEFT JOIN orders_by_customer. A customer with no orders has no row in
the summary, so its count_orders comes back NULL. The outer SELECT therefore
writes that column as

    COALESCE("orders_by_customer"."count_orders", 0) AS "count_orders"

Only the COUNT column of a derived node reached by its own LEFT edge is
zero-filled. The key and AGG slot columns stay NULL (an average of nothing is
not 0), and a derived node reached by an INNER edge, or one inside an ANTI or
SEMI branch (not in the SELECT), is left alone.
"""

from collections.abc import Set

from brutal_sql.graph import Graph, JoinTree, JoinType, TableColumn, output_tables
from brutal_sql.sql.identifiers import SqlBuildError, quote_identifier


def zero_filled_columns(graph: Graph, tree: JoinTree) -> frozenset[TableColumn]:
    """Return the COUNT columns of the derived nodes tree joins with LEFT.

    Each is the derived node's count_<source> column, for an output table of
    the tree whose incoming edge is LEFT. Raises SqlBuildError if graph is not
    a Graph or tree is not a JoinTree, and GraphError for a table that is not
    in graph.
    """
    if not isinstance(graph, Graph):
        raise SqlBuildError(f"not a Graph: {graph!r}")
    if not isinstance(tree, JoinTree):
        raise SqlBuildError(f"not a JoinTree: {tree!r}")
    outputs = set(output_tables(tree))
    columns = set()
    for edge in tree.edges:
        if edge.join_type is not JoinType.LEFT or edge.child_table not in outputs:
            continue
        source = graph.get_node(edge.child_table).derived_from
        if source is not None and source.count_output_column is not None:
            columns.add(TableColumn(edge.child_table, source.count_output_column))
    return frozenset(columns)


def select_expression(column: TableColumn, zero_filled: Set[TableColumn]) -> str:
    """Return "table"."column", or COALESCE(..., 0) AS "column" if zero-filled.

    Raises SqlBuildError if column is not a TableColumn.
    """
    if not isinstance(column, TableColumn):
        raise SqlBuildError(f"not a TableColumn: {column!r}")
    name = quote_identifier(column.column)
    qualified = f"{quote_identifier(column.table)}.{name}"
    if column in zero_filled:
        return f"COALESCE({qualified}, 0) AS {name}"
    return qualified
