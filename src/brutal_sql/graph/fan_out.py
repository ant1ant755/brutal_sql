"""Fan-out check: which tables have their rows repeated by a join tree.

Joining from the referenced ("one") side of a foreign key to its referencing
("many") side repeats each "one" row once per matching "many" row, so
SUM(orders.total_amount) over orders JOIN order_items counts an order once
per item. A table is repeated when the path from it to another output table
crosses such an edge. Tables inside ANTI or SEMI branches are only filters
and repeat nothing. A derived node's edge to its key's table is one-to-one
(one summary row per key value), so it repeats nothing itself; it still
links the tables on its two sides. COUNT(DISTINCT key) stays correct and is
never dropped.
"""

from brutal_sql.graph.aggregation_shape import AggSlot, CountItem
from brutal_sql.graph.count_items import aggregate_item_sets
from brutal_sql.graph.entity import EdgeType
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.join_tree import JoinTree, TreeEdge
from brutal_sql.graph.output_tables import output_tables
from brutal_sql.graph.schema_graph import Graph

ItemSets = list[tuple[tuple[AggSlot, ...], tuple[CountItem, ...]]]


def referenced_table(graph: Graph, tree_edge: TreeEdge) -> str:
    """Return the "one" side of a tree edge: the table its foreign key points at.

    The edge is found on the parent by edge_id and child table, as the
    JoinTree checks do. Raises GraphError if the graph has no such edge.
    """
    for edge in graph.get_node(tree_edge.parent_table).edges:
        if edge.edge_id == tree_edge.edge_id and (
            edge.target_table == tree_edge.child_table
        ):
            if edge.edge_type == EdgeType.FORWARD:
                return tree_edge.child_table
            return tree_edge.parent_table
    raise GraphError(
        f"no edge {tree_edge.edge_id!r} from {tree_edge.parent_table!r} to "
        f"{tree_edge.child_table!r} in the graph"
    )


def repeated_tables(graph: Graph, tree: JoinTree) -> list[str]:
    """Return the output tables whose rows the tree's joins repeat, by name.

    Raises JoinTreeError if tree is not a JoinTree.
    """
    outputs = set(output_tables(tree))
    joins = [e for e in tree.edges if {e.parent_table, e.child_table} <= outputs]
    repeated: set[str] = set()
    for edge in joins:
        if _is_one_to_one(graph, edge):
            continue
        others = [other for other in joins if other is not edge]
        repeated |= _side_of(referenced_table(graph, edge), others)
    return sorted(repeated)


def _is_one_to_one(graph: Graph, tree_edge: TreeEdge) -> bool:
    """True when the tree edge touches a derived node: one row per key value."""
    tables = (tree_edge.parent_table, tree_edge.child_table)
    return any(graph.get_node(table).is_derived for table in tables)


def _side_of(start: str, edges: list[TreeEdge]) -> set[str]:
    """Return the tables connected to start by the given tree edges."""
    reached = {start}
    changed = True
    while changed:
        changed = False
        for edge in edges:
            pair = {edge.parent_table, edge.child_table}
            if pair & reached and not pair <= reached:
                reached |= pair
                changed = True
    return reached


def fan_out_safe_item_sets(graph: Graph, tree: JoinTree, max_aggs: int) -> ItemSets:
    """Return aggregate_item_sets without any AGG slot on a repeated table.

    Count items are kept: a distinct key count is right even over repeated
    rows. Raises GraphError if max_aggs is not an integer of at least 0.
    """
    repeated = set(repeated_tables(graph, tree))
    return [
        (slots, counts)
        for slots, counts in aggregate_item_sets(graph, tree, max_aggs)
        if not any(slot.table in repeated for slot in slots)
    ]
