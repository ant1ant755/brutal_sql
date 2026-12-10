"""Edges of derived nodes: join a summary back to its key's table (M4.03).

A derived node such as orders_by_customer(customer_id, count_orders) joins
only the table its key references, along orders_by_customer.customer_id ->
customer.id. The edge is built like a foreign key (a forward and a backward
edge) with its own edge_id. It is one-to-one, one summary row per key value,
and NOT NULL, since rows with a NULL key are left out of the summary.

Cap ("join back only on a key"): a derived node has at most that one forward
edge, its key's table has at most the one backward edge to it, and no other
edge touches a derived node. Both edges must carry the node's own edge_id
(derived_edge_id) and nullable=False. Graph checks all of this when nodes and
foreign keys are added, and so when a graph is loaded from JSON; the
require_* functions here are Graph's internal checks.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from brutal_sql.graph.derived_source import DerivedSource
from brutal_sql.graph.entity import Edge, EdgeType, EntityNode
from brutal_sql.graph.errors import GraphError

if TYPE_CHECKING:
    from brutal_sql.graph.schema_graph import Graph

FORWARD_VERB = "summarises"
BACKWARD_VERB = "summarised by"


def derived_key_target(graph: "Graph", node: EntityNode) -> tuple[str, str]:
    """Return the (table, column) the derived node's key references.

    It is the target of the source table's one-column foreign key on the key
    column, e.g. ("customer", "id") for orders_by_customer. Raises GraphError
    if node is not derived, or the source has no such foreign key or several
    to different targets (the key's table would be ambiguous).
    """
    definition = _definition(node)
    source = graph.get_node(definition.source_table)
    targets = {
        (edge.target_table, edge.target_table_field)
        for edge in source.edges
        if edge.edge_type is EdgeType.FORWARD
        and edge.source_fields == (definition.key_column,)
    }
    if len(targets) != 1:
        raise GraphError(
            f"derived node {node.name!r}: {definition.source_table}."
            f"{definition.key_column} must be exactly one one-column foreign "
            f"key, found {len(targets)}"
        )
    return targets.pop()


def derived_edge_id(graph: "Graph", node: EntityNode) -> str:
    """Return the derived node's own edge_id, unique as derived names are unique.

    Example: orders_by_customer(customer_id)->customer(id). Raises GraphError
    if node is not derived.
    """
    target_table, target_column = derived_key_target(graph, node)
    key = _definition(node).key_column
    return f"{node.name}({key})->{target_table}({target_column})"


def add_derived_node_edges(graph: "Graph", node_name: str) -> tuple[Edge, Edge]:
    """Add the forward and backward edge between a derived node and its key's table.

    Returns (forward, backward); both share the node's edge_id and are NOT
    NULL. Raises NodeNotFoundError for an unknown node, GraphError if it is
    not derived, and DuplicateEdgeError or GraphError if it already has them.
    """
    node = graph.get_node(node_name)
    target_table, target_column = derived_key_target(graph, node)
    return graph.add_foreign_key(
        node.name,
        _definition(node).key_column,
        target_table,
        target_column,
        FORWARD_VERB,
        BACKWARD_VERB,
        edge_id=derived_edge_id(graph, node),
        nullable=False,
    )


def require_derived_edges(graph: "Graph", node: EntityNode) -> None:
    """Raise GraphError if any edge of node breaks the derived node cap."""
    for position, edge in enumerate(node.edges):
        require_derived_edge(graph, node, edge, node.edges[:position])


def require_derived_key_edges(
    graph: "Graph",
    source_node: EntityNode,
    forward: Edge,
    target_node: EntityNode,
    backward: Edge,
) -> None:
    """Raise GraphError if a new foreign key's two edges break the cap.

    Graph.add_composite_foreign_key calls this before adding either edge.
    """
    require_derived_edge(graph, source_node, forward, source_node.edges)
    require_derived_edge(graph, target_node, backward, target_node.edges)


def require_derived_edge(
    graph: "Graph", node: EntityNode, edge: Edge, existing: Sequence[Edge]
) -> None:
    """Raise GraphError unless edge, added to node after existing, keeps the cap.

    An edge from a derived node must be its one key edge; an edge into a
    derived node must be the one matching backward edge from its key's table.
    """
    if node.is_derived:
        _require_key_edge(graph, node, edge, existing)
    if edge.target_table == node.name:
        return
    target = graph.get_node(edge.target_table)
    if target.is_derived:
        _require_back_edge(graph, node, edge, target, existing)


def _definition(node: EntityNode) -> DerivedSource:
    """Return the node's derived definition; raise GraphError if not derived."""
    if not isinstance(node, EntityNode) or node.derived_from is None:
        raise GraphError(f"not a derived node: {node!r}")
    return node.derived_from


def _require_key_edge(
    graph: "Graph", node: EntityNode, edge: Edge, existing: Sequence[Edge]
) -> None:
    """Require edge to be the derived node's only edge: key -> key's table."""
    target_table, target_column = derived_key_target(graph, node)
    key = _definition(node).key_column
    wanted = (EdgeType.FORWARD, target_table, ((key, target_column),))
    if (edge.edge_type, edge.target_table, edge.column_pairs) != wanted:
        raise GraphError(
            f"derived node {node.name!r} joins only {target_table}.{target_column} "
            f"on its key {key!r}, not {edge.target_table!r} on {edge.column_pairs!r}"
        )
    _require_edge_identity(graph, node, edge)
    if existing:
        raise GraphError(f"derived node {node.name!r} already has its key edge")


def _require_back_edge(
    graph: "Graph",
    node: EntityNode,
    edge: Edge,
    derived: EntityNode,
    existing: Sequence[Edge],
) -> None:
    """Require edge to be the one backward edge from the key's table to derived."""
    target_table, target_column = derived_key_target(graph, derived)
    key = _definition(derived).key_column
    wanted = (EdgeType.BACKWARD, target_table, ((target_column, key),))
    if (edge.edge_type, node.name, edge.column_pairs) != wanted:
        raise GraphError(
            f"only {target_table}.{target_column} joins derived node "
            f"{derived.name!r}, not {node.name!r} on {edge.column_pairs!r}"
        )
    _require_edge_identity(graph, derived, edge)
    if any(other.target_table == derived.name for other in existing):
        raise GraphError(f"{node.name!r} already joins derived node {derived.name!r}")


def _require_edge_identity(graph: "Graph", derived: EntityNode, edge: Edge) -> None:
    """Require the derived node's own edge_id and nullable=False on edge."""
    edge_id = derived_edge_id(graph, derived)
    if edge.edge_id != edge_id:
        raise GraphError(
            f"edge of derived node {derived.name!r} must have edge_id {edge_id!r}, "
            f"got {edge.edge_id!r}"
        )
    if edge.nullable is not False:
        raise GraphError(
            f"edge {edge_id!r} of derived node {derived.name!r} cannot be nullable"
        )
