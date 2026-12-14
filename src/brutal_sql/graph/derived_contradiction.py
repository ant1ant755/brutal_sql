"""Trees whose join is always empty: a summary and its source disagree (ANT-90).

A derived node D summarises source S grouped by S's foreign key k to table
P, so D has a row for a P row exactly when S has a row pointing at it. When
the same tree also joins S to P along k, the two joins must agree: if one
needs an S row for P (INNER or SEMI) and the other needs none (ANTI), no row
can pass. customer INNER orders_by_customer ANTI orders is always empty.
An ungrouped COUNT or SUM over such a join still gives one row, but only a
constant 0 or NULL, so these trees carry no information either way.

An ANTI-joined source must add no condition below it: customer ANTI
(orders INNER order_items) only asks for no order with items. A join below
it that every row passes (INNER or SEMI along a NOT NULL foreign key held by
the upper table, e.g. order_items INNER products) adds no condition. LEFT
needs nothing, so it never contradicts. P must sit in the part of the tree
that has to match (reached from the root through INNER and SEMI edges only);
inside an ANTI or LEFT branch a contradiction only empties the branch.

This is the mirror case of repeats_its_source (graph/derived_key.py), and
candidate_trees drops these trees the same way.
"""

from brutal_sql.graph.derived_edges import derived_key_target
from brutal_sql.graph.derived_key import source_edge_id
from brutal_sql.graph.entity import Edge, EdgeType
from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType, TreeEdge
from brutal_sql.graph.join_variants import edges_below
from brutal_sql.graph.schema_graph import Graph

MATCHING = (JoinType.INNER, JoinType.SEMI)


def contradicts_its_source(graph: Graph, tree: JoinTree) -> bool:
    """True when a derived node of tree and its own source need opposite rows.

    The join of such a tree never returns a row (module docstring). A tree without a
    derived node, or whose source is absent or LEFT-joined, is never one.
    Raises JoinTreeError if graph is not a Graph or tree is not a JoinTree,
    and NodeNotFoundError for a table not in graph.
    """
    if not isinstance(graph, Graph) or not isinstance(tree, JoinTree):
        raise JoinTreeError("contradicts_its_source needs a Graph and a JoinTree")
    summaries = [t for t in tree.tables if graph.get_node(t).is_derived]
    return any(_summary_contradicts(graph, tree, name) for name in summaries)


def _summary_contradicts(graph: Graph, tree: JoinTree, summary: str) -> bool:
    """True when this derived node and its source edge need opposite rows."""
    node = graph.get_node(summary)
    key_table, _ = derived_key_target(graph, node)
    summary_edge = _edge_between(tree, summary, key_table)
    source_edge = _edge_between(tree, node.derived_from.source_table, key_table)
    if summary_edge is None or source_edge is None:
        return False
    if source_edge.edge_id != source_edge_id(graph, node):
        return False
    if key_table not in _matched_tables(tree):
        return False
    if _need(source_edge) == -1 and not _adds_no_condition(graph, tree, source_edge):
        return False
    return {_need(summary_edge), _need(source_edge)} == {1, -1}


def _matched_tables(tree: JoinTree) -> set[str]:
    """The root and every table reached from it through INNER or SEMI edges."""
    reached, changed = {tree.root}, True
    while changed:
        matched = {
            edge.child_table
            for edge in tree.edges
            if edge.parent_table in reached and edge.join_type in MATCHING
        }
        changed = not matched <= reached
        reached |= matched
    return reached


def _need(edge: TreeEdge) -> int:
    """+1 if edge needs a matching row across it, -1 if it needs none, else 0."""
    if edge.join_type in MATCHING:
        return 1
    return -1 if edge.join_type is JoinType.ANTI else 0


def _edge_between(tree: JoinTree, one: str, other: str) -> TreeEdge | None:
    """The tree edge joining two tables, or None."""
    for edge in tree.edges:
        if {edge.parent_table, edge.child_table} == {one, other}:
            return edge
    return None


def _adds_no_condition(graph: Graph, tree: JoinTree, anti_edge: TreeEdge) -> bool:
    """True when every edge under an ANTI edge is passed by every row."""
    return all(_always_passes(graph, edge) for edge in edges_below(tree, anti_edge))


def _always_passes(graph: Graph, tree_edge: TreeEdge) -> bool:
    """True for an INNER or SEMI join along a NOT NULL key held by its parent."""
    edge = _graph_edge(graph, tree_edge)
    return (
        tree_edge.join_type in MATCHING
        and edge.edge_type == EdgeType.FORWARD
        and not edge.nullable
    )


def _graph_edge(graph: Graph, tree_edge: TreeEdge) -> Edge:
    """The graph edge a tree edge follows, looked up on its parent."""
    for edge in graph.get_node(tree_edge.parent_table).edges:
        if (edge.edge_id, edge.target_table) == (
            tree_edge.edge_id,
            tree_edge.child_table,
        ):
            return edge
    raise JoinTreeError(f"no graph edge {tree_edge.edge_id!r} under {tree_edge}")
