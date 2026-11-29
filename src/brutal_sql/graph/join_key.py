"""A canonical key per join tree: two trees with the same key are one query.

Different roots can give the same query: customer JOIN orders and orders JOIN
customer return the same rows. The key is the tree's set of tables plus the
set of (edge_id, join_type, kept_side) over its edges, where an INNER edge has
no kept side ("") and a LEFT, ANTI or SEMI edge keeps its parent table. The
wrapped flag is not part of the key: a LEFT bracket around a branch of LEFT
edges is the same query without it, and every other bracket is forced by the
tree's rules. Tables and edges are sorted, so the order a tree lists them in
does not matter. The key only merges trees that differ by root or by the
wrapped flag; it does not prove other equivalences (e.g. orders SEMI
(order_items JOIN products) gives the same rows as orders SEMI order_items).
"""

from collections.abc import Iterable
from typing import NamedTuple

from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType

NO_KEPT_SIDE = ""


class CanonicalKey(NamedTuple):
    """Sorted tables and sorted (edge_id, join_type, kept_side) entries."""

    tables: tuple[str, ...]
    edges: tuple[tuple[str, str, str], ...]


def canonical_key(tree: JoinTree) -> CanonicalKey:
    """Return the key that is the same for every tree giving the same query.

    Raises JoinTreeError if tree is not a JoinTree.
    """
    if not isinstance(tree, JoinTree):
        raise JoinTreeError(f"not a JoinTree: {tree!r}")
    edges = []
    for edge in tree.edges:
        kept_side = NO_KEPT_SIDE
        if edge.join_type is not JoinType.INNER:
            kept_side = edge.parent_table
        edges.append((edge.edge_id, edge.join_type.value, kept_side))
    return CanonicalKey(tuple(sorted(tree.tables)), tuple(sorted(edges)))


def unique_join_trees(trees: Iterable[JoinTree]) -> list[JoinTree]:
    """Return the first tree for each canonical key, in input order.

    Raises JoinTreeError if any item is not a JoinTree.
    """
    seen: set[CanonicalKey] = set()
    unique = []
    for tree in trees:
        key = canonical_key(tree)
        if key not in seen:
            seen.add(key)
            unique.append(tree)
    return unique
