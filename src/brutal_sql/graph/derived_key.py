"""A canonical key that reads a filtering derived node as its source table (M4.10).

``customer`` ANTI ``orders_by_customer`` keeps the customers with no summary
row. A customer has a summary row exactly when it has an order (rows with a
NULL key are left out of the summary), so the query is the same as
``customer`` ANTI ``orders``. The same holds for SEMI, and for any derived
node inside an ANTI or SEMI branch: the branch only tests whether rows
exist, and the summary has a row for a key exactly when its source does.

derived_canonical_key is the M1.25 key (graph/join_key.py) with each such
derived node replaced by its source table, and its edge by the source's own
foreign key edge (same join type, same kept side). A derived node the outer
query selects from (INNER or LEFT, outside any ANTI/SEMI branch) is left
alone: its COUNT and AGG columns are what the query returns.

A filtering derived node whose own source is INNER-joined to its key table
along the same foreign key adds nothing (repeats_its_source), so such trees
are dropped as well.

The plain canonical_key, and so find_all_join_variants and its counts, do
not change; unique_derived_trees applies this key when candidates are
planned (candidates/candidate_count.py).
"""

from collections.abc import Iterable

from brutal_sql.graph.derived_edges import derived_key_target
from brutal_sql.graph.entity import EdgeType, EntityNode
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.join_key import NO_KEPT_SIDE, CanonicalKey
from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType, TreeEdge
from brutal_sql.graph.output_tables import output_tables
from brutal_sql.graph.schema_graph import Graph


def filtering_derived_nodes(graph: Graph, tree: JoinTree) -> list[str]:
    """Return the derived nodes of tree inside an ANTI or SEMI branch, in order.

    Raises JoinTreeError if graph is not a Graph or tree is not a JoinTree,
    and NodeNotFoundError for a table not in graph.
    """
    _require_inputs(graph, tree)
    selected = set(output_tables(tree))
    return [
        table
        for table in tree.tables
        if table not in selected and graph.get_node(table).is_derived
    ]


def source_edge_id(graph: Graph, node: EntityNode) -> str:
    """Return the edge_id of the source's foreign key a derived node groups by.

    For orders_by_customer that is the edge_id of orders.customer_id ->
    customer.id. Raises GraphError if node is not a derived node of graph.
    """
    target = derived_key_target(graph, node)
    definition = node.derived_from
    for edge in graph.get_node(definition.source_table).edges:
        if (
            edge.edge_type is EdgeType.FORWARD
            and edge.source_fields == (definition.key_column,)
            and (edge.target_table, edge.target_table_field) == target
        ):
            return edge.edge_id
    raise GraphError(f"derived node {node.name!r} has no source foreign key edge")


def derived_canonical_key(graph: Graph, tree: JoinTree) -> CanonicalKey:
    """Return the canonical key of tree, filtering derived nodes read as sources.

    Equals canonical_key(tree) when no derived node sits inside an ANTI or
    SEMI branch. Raises JoinTreeError for a wrong graph or tree, and
    GraphError for a derived node that does not fit graph.
    """
    filtering = set(filtering_derived_nodes(graph, tree))
    tables = [_table_key(graph, table, filtering) for table in tree.tables]
    edges = [_edge_key(graph, edge, filtering) for edge in tree.edges]
    return CanonicalKey(tuple(sorted(tables)), tuple(sorted(edges)))


def unique_derived_trees(graph: Graph, trees: Iterable[JoinTree]) -> list[JoinTree]:
    """Return trees without repeats of a derived_canonical_key, in input order.

    Trees with no filtering derived node are kept first in line, so
    customer ANTI orders always wins over customer ANTI orders_by_customer,
    whatever order they come in. Of trees that only map to each other, the
    first is kept. A tree whose filtering derived node repeats its own source
    (repeats_its_source) is dropped too: it is always empty (ANTI) or the
    same query without the branch (SEMI). Raises as derived_canonical_key
    does.
    """
    listed = list(trees)
    mapped = [bool(filtering_derived_nodes(graph, tree)) for tree in listed]
    seen = {
        derived_canonical_key(graph, tree)
        for tree, is_mapped in zip(listed, mapped)
        if not is_mapped
    }
    kept = []
    for tree, is_mapped in zip(listed, mapped):
        if is_mapped:
            if repeats_its_source(graph, tree):
                continue
            key = derived_canonical_key(graph, tree)
            if key in seen:
                continue
            seen.add(key)
        kept.append(tree)
    return kept


def repeats_its_source(graph: Graph, tree: JoinTree) -> bool:
    """True when a filtering derived node's source is INNER-joined on its key.

    customer INNER orders plus customer ANTI orders_by_customer can never
    return a row: the INNER join already proves the customer has an order,
    so its summary row exists. With SEMI the branch changes nothing. The
    source counts only when the tree joins it INNER along the very foreign
    key the derived node groups by (source_edge_id), between the source and
    the node's key table; a LEFT join, or a join on another foreign key, is
    a different query. Raises as filtering_derived_nodes does.
    """
    filtering = filtering_derived_nodes(graph, tree)
    inner_edges = {
        (edge.edge_id, frozenset((edge.parent_table, edge.child_table)))
        for edge in tree.edges
        if edge.join_type is JoinType.INNER
    }
    for name in filtering:
        node = graph.get_node(name)
        key_table, _ = derived_key_target(graph, node)
        pair = frozenset((key_table, node.derived_from.source_table))
        if (source_edge_id(graph, node), pair) in inner_edges:
            return True
    return False


def _table_key(graph: Graph, table: str, filtering: set[str]) -> str:
    """Return the table's name in the key: its source if it is filtering."""
    if table not in filtering:
        return table
    return graph.get_node(table).derived_from.source_table


def _edge_key(
    graph: Graph, edge: TreeEdge, filtering: set[str]
) -> tuple[str, str, str]:
    """Return (edge_id, join_type, kept_side), the source edge for a filtering node."""
    kept_side = NO_KEPT_SIDE
    if edge.join_type is not JoinType.INNER:
        kept_side = edge.parent_table
    edge_id = edge.edge_id
    if edge.child_table in filtering:
        edge_id = source_edge_id(graph, graph.get_node(edge.child_table))
    return (edge_id, edge.join_type.value, kept_side)


def _require_inputs(graph: object, tree: object) -> None:
    """Raise JoinTreeError unless graph is a Graph and tree a JoinTree."""
    if not isinstance(graph, Graph):
        raise JoinTreeError(f"not a Graph: {graph!r}")
    if not isinstance(tree, JoinTree):
        raise JoinTreeError(f"not a JoinTree: {tree!r}")
