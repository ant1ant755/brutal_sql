"""Join type variants of a join tree: re-rooting and LEFT joins.

LEFT keeps the parent side of an edge, so the root matters: the same edges
rooted at customer or at complaints keep different rows. Each variant is a
new JoinTree; the input tree is never changed.

Join types that are never generated, on purpose:

| Type            | Why not generated                                      |
| --------------- | ------------------------------------------------------ |
| RIGHT JOIN      | It is a LEFT JOIN written from the other side. The     |
|                 | generator already makes that LEFT join from the other  |
|                 | root.                                                  |
| FULL OUTER JOIN | Questions almost never ask for "both sides, matched or |
|                 | not". Can be added later if the benchmark needs it.    |
| CROSS JOIN      | Every join follows a foreign key. A join with no key   |
|                 | relationship is a cartesian product.                   |

JoinType has no member for them, and flow/test_no_excluded_joins_postgres.py
checks the SQL of every generated tree.
"""

from collections import deque
from dataclasses import dataclass, replace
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


def generate_left_variants(
    graph: Graph,
    tree: JoinTree,
    *,
    nested_left: bool = False,
    bracketed_left: bool = False,
) -> list[JoinTree]:
    """Return the LEFT variants of an all-INNER tree.

    For each root (tables by name), the tree is re-rooted and each non-empty
    set of eligible edges (see join_rules) becomes LEFT. By default only
    single-level sets are used: every LEFT edge's child is a leaf. With
    nested_left=True a LEFT edge may also have edges below it, as long as all
    of them are LEFT too (customer LEFT orders LEFT order_items). With
    bracketed_left=True a LEFT edge may instead keep its whole branch INNER
    inside brackets (wrapped=True): customer LEFT JOIN (orders JOIN
    order_items); edges inside the bracket need not be eligible. An unbracketed
    INNER edge is never placed under a LEFT edge. Raises JoinTreeError if the
    tree has a non-INNER edge.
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
        branch = {edge: set(edges_below(rooted, edge)) for edge in rooted.edges}
        modes = _LeftModes(nested_left, bracketed_left)
        for left_edges in _left_edge_sets(graph, rooted, branch, modes):
            variants.append(_with_left_edges(graph, rooted, left_edges, branch))
    return variants


def edges_below(tree: JoinTree, edge: TreeEdge) -> list[TreeEdge]:
    """Return every edge in the branch under edge's child, breadth-first.

    Raises JoinTreeError if edge is not an edge of the tree.
    """
    if edge not in tree.edges:
        raise JoinTreeError(f"edge {edge.edge_id!r} is not an edge of the tree")
    below: list[TreeEdge] = []
    tables = [edge.child_table]
    while tables:
        children = [e for e in tree.edges if e.parent_table in tables]
        below.extend(children)
        tables = [child.child_table for child in children]
    return below


@dataclass(frozen=True)
class _LeftModes:
    """Which LEFT shapes are allowed besides single-level LEFT."""

    nested_left: bool
    bracketed_left: bool


def _left_edge_sets(
    graph: Graph,
    tree: JoinTree,
    branch: dict[TreeEdge, set[TreeEdge]],
    modes: _LeftModes,
) -> list[tuple[TreeEdge, ...]]:
    """Return each non-empty set of eligible edges that may all be LEFT.

    A chosen edge either has its whole branch chosen too (plain LEFT; with
    edges below only if nested_left) or, with bracketed_left, has none of its
    branch chosen and keeps that branch INNER inside brackets.
    """
    candidates = [
        edge
        for edge in tree.edges
        if is_tree_edge_outer_eligible(graph, edge)
        and (modes.nested_left or modes.bracketed_left or not branch[edge])
    ]
    return [
        chosen
        for size in range(1, len(candidates) + 1)
        for chosen in combinations(candidates, size)
        if all(_fits(branch[edge], set(chosen), modes) for edge in chosen)
    ]


def _fits(below: set[TreeEdge], chosen: set[TreeEdge], modes: _LeftModes) -> bool:
    """True when a chosen edge with this branch is a plain or bracketed LEFT."""
    plain = below <= chosen and (modes.nested_left or not below)
    bracketed = modes.bracketed_left and bool(below) and not below & chosen
    return plain or bracketed


def _with_left_edges(
    graph: Graph,
    tree: JoinTree,
    left_edges: tuple[TreeEdge, ...],
    branch: dict[TreeEdge, set[TreeEdge]],
) -> JoinTree:
    """Return the tree with the given edges LEFT; a LEFT over INNER is wrapped."""
    chosen = set(left_edges)
    edges = tuple(
        (
            replace(
                edge,
                join_type=JoinType.LEFT,
                wrapped=bool(branch[edge]) and not branch[edge] & chosen,
            )
            if edge in chosen
            else edge
        )
        for edge in tree.edges
    )
    return JoinTree(tree.root, tree.tables, edges, graph=graph)


def generate_anti_variants(
    graph: Graph, tree: JoinTree, *, anti_branches: bool = False
) -> list[JoinTree]:
    """Return every single-edge ANTI variant of an all-INNER tree.

    For each root (tables by name), the tree is re-rooted and each eligible
    edge (see join_rules) becomes ANTI with wrapped=True: keep the parent rows
    that have no matching child (NOT EXISTS). One ANTI edge per variant. By
    default only edges whose child is a leaf are used; with anti_branches=True
    an edge with a branch below it is used too, and the whole branch stays
    INNER inside the NOT EXISTS (customers who never ordered a product).
    Raises JoinTreeError if the tree has a non-INNER edge.
    """
    return _single_filter_variants(graph, tree, JoinType.ANTI, anti_branches)


def generate_semi_variants(
    graph: Graph, tree: JoinTree, *, semi_branches: bool = False
) -> list[JoinTree]:
    """Return every single-edge SEMI variant of an all-INNER tree.

    Like generate_anti_variants, but the eligible edge becomes SEMI with
    wrapped=True: keep the parent rows that have at least one matching child,
    each once (EXISTS). Customers who placed an order. One SEMI edge per
    variant. By default only edges whose child is a leaf are used; with
    semi_branches=True an edge with a branch below it is used too, and the
    whole branch stays INNER inside the EXISTS (customers who ordered at least
    one product). Raises JoinTreeError if the tree has a non-INNER edge.
    """
    return _single_filter_variants(graph, tree, JoinType.SEMI, semi_branches)


def _single_filter_variants(
    graph: Graph, tree: JoinTree, join_type: JoinType, branches: bool
) -> list[JoinTree]:
    """Return the variants with one eligible edge made join_type (ANTI/SEMI)."""
    _require_all_inner(tree, join_type.name)
    variants = []
    for root in sorted(tree.tables):
        rooted = reroot_tree(graph, tree, root)
        for edge in rooted.edges:
            if not is_tree_edge_outer_eligible(graph, edge):
                continue
            if edges_below(rooted, edge) and not branches:
                continue
            marked = replace(edge, join_type=join_type, wrapped=True)
            edges = tuple(marked if e == edge else e for e in rooted.edges)
            variants.append(JoinTree(root, rooted.tables, edges, graph=graph))
    return variants


def _require_all_inner(tree: JoinTree, kind: str) -> None:
    """Raise JoinTreeError unless every edge of the tree is INNER."""
    for edge in tree.edges:
        if edge.join_type is not JoinType.INNER:
            raise JoinTreeError(
                f"edge {edge.edge_id!r} is {edge.join_type}; {kind} variants start "
                "from an all-INNER tree"
            )
