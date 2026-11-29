"""Every set of columns a join tree can be grouped by, up to max_groupby.

Eligible columns have role key, category or date and sit in an output table
of the tree (see output_tables). When the tree joins two output tables on a
foreign key, the foreign key column holds the same values as the key it
references (orders.customer_id = customer.id), so only the referenced key is
kept. That also holds under a LEFT join: on the kept foreign key side the two
are NULL together, and on the kept referenced side the foreign key column
would lump every unmatched row into one NULL group, so the referenced key is
the finer choice. Sets come by size, then by column names; the empty set (no
GROUP BY) comes first.
"""

from itertools import combinations

from brutal_sql.graph.aggregation_shape import GROUP_ROLES, TableColumn
from brutal_sql.graph.entity import EdgeType
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.join_tree import JoinTree, TreeEdge
from brutal_sql.graph.output_tables import output_tables
from brutal_sql.graph.schema_graph import Graph


def eligible_group_columns(graph: Graph, tree: JoinTree) -> list[TableColumn]:
    """Return the tree's groupable columns, sorted by table then column.

    Raises JoinTreeError if tree is not a JoinTree.
    """
    outputs = output_tables(tree)
    redundant = _redundant_foreign_key_columns(graph, tree, set(outputs))
    columns = [
        TableColumn(table, attribute.name)
        for table in outputs
        for attribute in graph.get_node(table).attributes
        if attribute.role in GROUP_ROLES
    ]
    return sorted(column for column in columns if column not in redundant)


def _redundant_foreign_key_columns(
    graph: Graph, tree: JoinTree, outputs: set[str]
) -> set[TableColumn]:
    """Return the foreign key columns of tree edges joining two output tables."""
    redundant = set()
    for tree_edge in tree.edges:
        if {tree_edge.parent_table, tree_edge.child_table} <= outputs:
            redundant.update(_foreign_key_columns(graph, tree_edge))
    return redundant


def _foreign_key_columns(graph: Graph, tree_edge: TreeEdge) -> list[TableColumn]:
    """Return the referencing columns of the foreign key a tree edge follows.

    The edge is found on the parent table by edge_id and child table, as the
    JoinTree checks do, because a constraint name is only unique per table. A
    forward edge holds the key on the parent; a backward edge on the child.
    """
    for edge in graph.get_node(tree_edge.parent_table).edges:
        if edge.edge_id != tree_edge.edge_id:
            continue
        if edge.target_table != tree_edge.child_table:
            continue
        if edge.edge_type == EdgeType.FORWARD:
            return [TableColumn(tree_edge.parent_table, c) for c in edge.source_fields]
        return [TableColumn(tree_edge.child_table, c) for c in edge.target_fields]
    raise GraphError(
        f"no edge {tree_edge.edge_id!r} from {tree_edge.parent_table!r} to "
        f"{tree_edge.child_table!r} in the graph"
    )


def group_by_sets(
    graph: Graph, tree: JoinTree, max_groupby: int
) -> list[tuple[TableColumn, ...]]:
    """Return every set of 0 to max_groupby eligible columns, in a stable order.

    Raises GraphError if max_groupby is not an integer of at least 0.
    """
    require_cap(max_groupby, "max_groupby")
    columns = eligible_group_columns(graph, tree)
    return [
        group
        for size in range(min(max_groupby, len(columns)) + 1)
        for group in combinations(columns, size)
    ]


def require_cap(value: object, name: str) -> None:
    """Raise GraphError unless value is an int (not a bool) of at least 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GraphError(f"{name} must be an integer of at least 0, got {value!r}")
