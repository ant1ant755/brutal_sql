"""Which tree edges can be LEFT, ANTI or SEMI joins.

LEFT, ANTI and SEMI keep the parent side of an edge and test whether the child
side matches. That only means something when a parent row can have no match:

* The parent is the referenced side (a backward edge, e.g. customer -> orders):
  always eligible; a customer can have no orders.
* The parent holds the foreign key (a forward edge, e.g. complaints -> orders):
  eligible only if the key is nullable. With a NOT NULL key every row matches.
* The parent is a mirror walked back to its physical table (managers ->
  employee): never eligible. A mirror holds only referenced rows, so every
  row matches.
* The parent is a derived node walked to its key's table (orders_by_customer
  -> customer): never eligible. Every summary row has its key's row, like a
  NOT NULL foreign key. The other way (customer -> orders_by_customer) is a
  backward edge, so eligible: a customer can have no summary row.
"""

from brutal_sql.graph.entity import Edge, EdgeType
from brutal_sql.graph.join_tree import JoinTreeError, TreeEdge
from brutal_sql.graph.schema_graph import Graph


def is_outer_eligible(graph: Graph, parent: str, edge: Edge) -> bool:
    """True when the edge, walked from parent, can be a LEFT, ANTI or SEMI join.

    Raises JoinTreeError if the edge does not start at parent, and
    NodeNotFoundError for an unknown parent.
    """
    node = graph.get_node(parent)
    if edge not in node.edges:
        raise JoinTreeError(f"edge {edge.edge_id!r} does not start at {parent!r}")
    if node.is_derived:
        return False
    mirror = node.mirror_of
    if mirror is not None and edge.target_table == mirror.physical_table:
        return False
    if edge.edge_type == EdgeType.BACKWARD:
        return True
    return edge.nullable


def is_tree_edge_outer_eligible(graph: Graph, tree_edge: TreeEdge) -> bool:
    """Apply is_outer_eligible to a join tree edge, walked parent -> child.

    Raises JoinTreeError if the graph has no such edge from parent to child.
    """
    parent = graph.get_node(tree_edge.parent_table)
    for edge in parent.edges:
        if (
            edge.edge_id == tree_edge.edge_id
            and edge.target_table == tree_edge.child_table
        ):
            return is_outer_eligible(graph, tree_edge.parent_table, edge)
    raise JoinTreeError(
        f"edge_id {tree_edge.edge_id!r} does not join "
        f"{tree_edge.parent_table!r} to {tree_edge.child_table!r}"
    )
