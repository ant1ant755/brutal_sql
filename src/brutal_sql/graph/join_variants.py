"""Join type variants of a join tree: re-rooting and LEFT joins.

LEFT keeps the parent side of an edge, so the root matters: the same edges
rooted at customer or at complaints keep different rows. Each variant is a
new JoinTree; the input tree is never changed.
"""

from collections import deque
from dataclasses import replace
from itertools import combinations

from brutal_sql.graph.join_rules import is_tree_edge_outer_eligible
from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType, TreeEdge
from brutal_sql.graph.schema_graph import Graph


def reroot_tree(graph: Graph, tree: JoinTree, root: str) -> JoinTree:
    """Return the tree with every edge pointing away from a new root.

    Join types and wrapped flags stay on their edges. Raises JoinTreeError if
    root is not a table of the tree.
    """
    if root not in tree.tables:
        raise JoinTreeError(f"root {root!r} is not a table of the tree")
    edges = []
    reached = {root}
    queue = deque([root])
    while queue:
        parent = queue.popleft()
        for edge in tree.edges:
            if parent not in (edge.parent_table, edge.child_table):
                continue
            child = (
                edge.child_table if edge.parent_table == parent else edge.parent_table
            )
            if child not in reached:
                reached.add(child)
                queue.append(child)
                edges.append(replace(edge, parent_table=parent, child_table=child))
    return JoinTree(root, tree.tables, tuple(edges), graph=graph)


def generate_left_variants(graph: Graph, tree: JoinTree) -> list[JoinTree]:
    """Return every single-level LEFT variant of an all-INNER tree.

    For each root (tables by name), the tree is re-rooted and each non-empty
    set of eligible edges (see join_rules) whose children are leaves becomes
    LEFT. A LEFT edge with edges below it is left to later tickets. Raises
    JoinTreeError if the tree has a non-INNER edge.
    """
    for edge in tree.edges:
        if edge.join_type is not JoinType.INNER:
            raise JoinTreeError(
                f"edge {edge.edge_id!r} is {edge.join_type}; LEFT variants start "
                "from an all-INNER tree"
            )
    variants = []
    for root in sorted(tree.tables):
        rooted = reroot_tree(graph, tree, root)
        for left_edges in _single_level_left_sets(graph, rooted):
            variants.append(_with_left_edges(graph, rooted, left_edges))
    return variants


def _single_level_left_sets(graph: Graph, tree: JoinTree) -> list[tuple[TreeEdge, ...]]:
    """Return each non-empty set of eligible edges whose children are leaves."""
    parents = {edge.parent_table for edge in tree.edges}
    candidates = [
        edge
        for edge in tree.edges
        if edge.child_table not in parents and is_tree_edge_outer_eligible(graph, edge)
    ]
    return [
        chosen
        for size in range(1, len(candidates) + 1)
        for chosen in combinations(candidates, size)
    ]


def _with_left_edges(
    graph: Graph, tree: JoinTree, left_edges: tuple[TreeEdge, ...]
) -> JoinTree:
    """Return the tree with the given edges turned into LEFT joins."""
    edges = tuple(
        replace(edge, join_type=JoinType.LEFT) if edge in left_edges else edge
        for edge in tree.edges
    )
    return JoinTree(tree.root, tree.tables, edges, graph=graph)
