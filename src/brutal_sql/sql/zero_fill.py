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

When the derived node's parent may itself be missing (a LEFT edge sits
between the root and the parent, as in customer LEFT JOIN orders LEFT JOIN
order_items_by_order), there is nothing to count for a customer with no
orders, so the 0 is guarded by the parent's join columns:

    CASE WHEN "orders"."id" IS NOT NULL
    THEN COALESCE("order_items_by_order"."count_order_items", 0)
    END AS "count_order_items"

Inside an aggregation the same expression, without the alias, is what the
AGG slot aggregates (zero_filled_expression), so AVG over a LEFT-joined count
counts a customer with no orders as 0 instead of skipping it.
"""

from collections.abc import Mapping, Set

from brutal_sql.graph import (
    Graph,
    JoinTree,
    JoinType,
    TableColumn,
    TreeEdge,
    output_tables,
)
from brutal_sql.sql.identifiers import SqlBuildError, quote_identifier

ZeroFillGuards = Mapping[TableColumn, tuple[TableColumn, ...]]
"""Each zero-filled column with the parent columns that must be non-NULL."""


def zero_filled_columns(graph: Graph, tree: JoinTree) -> frozenset[TableColumn]:
    """Return the COUNT columns of the derived nodes tree joins with LEFT.

    Each is the derived node's count_<source> column, for an output table of
    the tree whose incoming edge is LEFT. Raises SqlBuildError if graph is not
    a Graph or tree is not a JoinTree, and GraphError for a table that is not
    in graph.
    """
    return frozenset(zero_fill_guards(graph, tree))


def zero_fill_guards(
    graph: Graph, tree: JoinTree
) -> dict[TableColumn, tuple[TableColumn, ...]]:
    """Return each zero-filled column with its guard: the parent's join columns.

    The guard is empty when the parent is always present (no LEFT edge from
    the root down to it). Raises as zero_filled_columns does, and
    SqlBuildError for a tree edge that is not in graph.
    """
    if not isinstance(graph, Graph):
        raise SqlBuildError(f"not a Graph: {graph!r}")
    if not isinstance(tree, JoinTree):
        raise SqlBuildError(f"not a JoinTree: {tree!r}")
    outputs = set(output_tables(tree))
    guards = {}
    for edge in tree.edges:
        column = _count_column(graph, edge, outputs)
        if column is None:
            continue
        missing = _parent_may_be_missing(tree, edge.parent_table)
        guards[column] = _parent_join_columns(graph, edge) if missing else ()
    return guards


def _count_column(graph: Graph, edge: TreeEdge, outputs: set) -> TableColumn | None:
    """Return the COUNT column of a LEFT-joined derived output child, else None."""
    if edge.join_type is not JoinType.LEFT or edge.child_table not in outputs:
        return None
    source = graph.get_node(edge.child_table).derived_from
    if source is None or source.count_output_column is None:
        return None
    return TableColumn(edge.child_table, source.count_output_column)


def _parent_may_be_missing(tree: JoinTree, table: str) -> bool:
    """True when a LEFT edge sits on the path from the root down to table."""
    reached_by = {edge.child_table: edge for edge in tree.edges}
    while table in reached_by:
        above = reached_by[table]
        if above.join_type is JoinType.LEFT:
            return True
        table = above.parent_table
    return False


def _parent_join_columns(graph: Graph, edge: TreeEdge) -> tuple[TableColumn, ...]:
    """Return the parent-side columns of edge's ON condition."""
    for candidate in graph.get_node(edge.parent_table).edges:
        if (
            candidate.edge_id == edge.edge_id
            and candidate.target_table == edge.child_table
        ):
            return tuple(
                TableColumn(edge.parent_table, parent_column)
                for parent_column, _ in candidate.column_pairs
            )
    raise SqlBuildError(f"edge {edge.edge_id!r} is not in the graph")


def select_expression(
    column: TableColumn, zero_filled: Set[TableColumn] | ZeroFillGuards
) -> str:
    """Return "table"."column", or its zero-filled form if column is zero-filled.

    zero_filled is a set of columns, or the zero_fill_guards mapping; a
    guarded column reads CASE WHEN <guards> IS NOT NULL THEN COALESCE(...)
    END. A zero-filled column keeps its name with AS "column". Raises
    SqlBuildError if column is not a TableColumn.
    """
    expression = zero_filled_expression(column, zero_filled)
    if column not in zero_filled:
        return expression
    return f"{expression} AS {quote_identifier(column.column)}"


def zero_filled_expression(
    column: TableColumn, zero_filled: Set[TableColumn] | ZeroFillGuards
) -> str:
    """Return the column's value expression, without an alias.

    "table"."column" for a column not in zero_filled, else COALESCE(..., 0),
    guarded by CASE WHEN as select_expression describes. An aggregate wraps
    it, e.g. AVG(COALESCE("orders_by_customer"."count_orders", 0)). Raises
    SqlBuildError if column is not a TableColumn.
    """
    if not isinstance(column, TableColumn):
        raise SqlBuildError(f"not a TableColumn: {column!r}")
    qualified = _qualified(column)
    if column not in zero_filled:
        return qualified
    filled = f"COALESCE({qualified}, 0)"
    guards = zero_filled[column] if isinstance(zero_filled, Mapping) else ()
    if guards:
        present = " AND ".join(f"{_qualified(guard)} IS NOT NULL" for guard in guards)
        filled = f"CASE WHEN {present} THEN {filled} END"
    return filled


def _qualified(column: TableColumn) -> str:
    """Return "table"."column"."""
    return f"{quote_identifier(column.table)}.{quote_identifier(column.column)}"
