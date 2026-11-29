"""Which tables of a join tree the outer query can select columns from.

Tables inside a wrapped ANTI or SEMI branch live only inside its NOT EXISTS /
EXISTS subquery: they filter the outer rows, but their columns are not
available outside it. Sentences, candidates and the SQL builder all need the
tables that are left.
"""

from collections import deque

from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType, TreeEdge

FILTER_JOIN_TYPES = frozenset({JoinType.ANTI, JoinType.SEMI})


def edges_outward(tree: JoinTree) -> list[TreeEdge]:
    """Return the tree's edges breadth-first from the root, in tree order.

    Raises JoinTreeError if tree is not a JoinTree.
    """
    _require_tree(tree)
    ordered: list[TreeEdge] = []
    queue = deque([tree.root])
    while queue:
        parent = queue.popleft()
        for edge in tree.edges:
            if edge.parent_table == parent:
                ordered.append(edge)
                queue.append(edge.child_table)
    return ordered


def output_tables(tree: JoinTree) -> list[str]:
    """Return the root, then every table reached without crossing ANTI or SEMI.

    For inner and LEFT trees this is every table, root first then breadth-first.
    Raises JoinTreeError if tree is not a JoinTree.
    """
    tables = [tree.root] if isinstance(tree, JoinTree) else []
    for edge in edges_outward(tree):
        if edge.join_type not in FILTER_JOIN_TYPES and edge.parent_table in tables:
            tables.append(edge.child_table)
    return tables


def _require_tree(tree: object) -> None:
    """Raise JoinTreeError unless tree is a JoinTree."""
    if not isinstance(tree, JoinTree):
        raise JoinTreeError(f"not a JoinTree: {tree!r}")
