"""Every combination of join types over the edges of a join tree.

The single-type generators (join_variants) add one kind of join at a time. A
real query mixes them: orders JOIN customer, and orders ANTI complaints
("orders with their customer that got no complaint"). Walking each edge from
the root outward, its allowed types depend on the edges above it:

- above it only INNER edges: INNER, or (when eligible, see join_rules) LEFT,
  LEFT wrapped around its branch (bracketed), ANTI or SEMI;
- inside an ANTI or SEMI branch: INNER only;
- inside a bracketed LEFT branch: INNER, LEFT or bracketed LEFT, but no ANTI
  or SEMI: customer LEFT JOIN (complaints LEFT JOIN orders);
- under an unwrapped LEFT edge: LEFT or bracketed LEFT only (an INNER edge
  there would turn the LEFT join into an inner join, see the JoinTree guard).

ANTI and SEMI edges are always wrapped: their whole branch sits inside the
NOT EXISTS / EXISTS subquery.
"""

from dataclasses import replace

from brutal_sql.graph.join_rules import is_tree_edge_outer_eligible
from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType, TreeEdge
from brutal_sql.graph.join_variants import reroot_tree
from brutal_sql.graph.output_tables import edges_outward
from brutal_sql.graph.schema_graph import Graph

FREE = "free"
INNER_ONLY = "inner only"
LEFT_ONLY = "left only"
BRACKETED = "bracketed"

_Option = tuple[TreeEdge, str]
_Partial = tuple[dict[str, TreeEdge], dict[str, str]]


def generate_join_variants(graph: Graph, tree: JoinTree) -> list[JoinTree]:
    """Return every join type assignment the rules allow, for every root.

    Roots are taken in table-name order; for each, the all-INNER tree comes
    first. The same query may appear under two roots (M1.25 removes those).
    Raises JoinTreeError if tree is not a JoinTree or has a non-INNER edge.
    """
    _require_inner_tree(tree)
    variants = []
    for root in sorted(tree.tables):
        rooted = reroot_tree(graph, tree, root)
        for chosen in _assignments(graph, rooted):
            edges = tuple(chosen[edge.child_table] for edge in rooted.edges)
            variants.append(JoinTree(root, rooted.tables, edges, graph=graph))
    return variants


def _assignments(graph: Graph, tree: JoinTree) -> list[dict[str, TreeEdge]]:
    """Return each allowed choice of typed edges, keyed by child table."""
    parents = {edge.parent_table for edge in tree.edges}
    partials: list[_Partial] = [({}, {tree.root: FREE})]
    for edge in edges_outward(tree):
        extended = []
        for chosen, contexts in partials:
            context = contexts[edge.parent_table]
            has_branch = edge.child_table in parents
            for typed, child in _edge_options(graph, edge, context, has_branch):
                extended.append(
                    (
                        {**chosen, edge.child_table: typed},
                        {**contexts, edge.child_table: child},
                    )
                )
        partials = extended
    return [chosen for chosen, _ in partials]


def _edge_options(
    graph: Graph, edge: TreeEdge, context: str, has_branch: bool
) -> list[_Option]:
    """Return (typed edge, context for its child) pairs allowed for edge."""
    if context == INNER_ONLY:
        return [(edge, INNER_ONLY)]
    options = [] if context == LEFT_ONLY else [(edge, context)]
    if not is_tree_edge_outer_eligible(graph, edge):
        return options
    options.append((replace(edge, join_type=JoinType.LEFT), LEFT_ONLY))
    if has_branch:
        bracketed = replace(edge, join_type=JoinType.LEFT, wrapped=True)
        options.append((bracketed, BRACKETED))
    if context == FREE:
        for join_type in (JoinType.ANTI, JoinType.SEMI):
            filtered = replace(edge, join_type=join_type, wrapped=True)
            options.append((filtered, INNER_ONLY))
    return options


def _require_inner_tree(tree: object) -> None:
    """Raise JoinTreeError unless tree is a JoinTree with only INNER edges."""
    if not isinstance(tree, JoinTree):
        raise JoinTreeError(f"not a JoinTree: {tree!r}")
    for edge in tree.edges:
        if edge.join_type is not JoinType.INNER:
            raise JoinTreeError(
                f"edge {edge.edge_id!r} is {edge.join_type}; join variants start "
                "from an all-INNER tree"
            )
