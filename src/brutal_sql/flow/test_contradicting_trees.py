"""Trees that can never return a row: a summary and its source disagree (ANT-90).

A derived node D summarises source S grouped by S's foreign key k to table
P, so D has a row for a P row exactly when S has a row pointing at it. When
the same tree also joins S to P along k, the two joins must agree: if one
needs an S row for P (INNER or SEMI) and the other needs none (ANTI), no row
can pass. customer INNER orders_by_customer ANTI orders is always empty.
An ANTI-joined source must add no condition below it: customer ANTI
(orders INNER order_items) only asks for no order with items. A join below
it that every row passes (INNER or SEMI along a NOT NULL foreign key held by
the upper table, e.g. order_items INNER products) adds no condition. LEFT
needs nothing, so it never contradicts. P must sit in the part of the tree
that has to match (reached from the root through INNER and SEMI edges only);
inside an ANTI or LEFT branch a contradiction only empties the branch.

This is the test-only reference for the rule, written apart from the
production contradicts_its_source (graph/derived_contradiction.py) that
candidate_trees uses to drop these trees; the two must agree on every tree.
"""

from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.flow.test_aggregation_report_postgres import graph_edge
from brutal_sql.flow.test_derived_brute_force import referencing_side
from brutal_sql.graph import (
    EdgeType,
    Graph,
    JoinTree,
    JoinType,
    TreeEdge,
    contradicts_its_source,
)
from brutal_sql.sentences.test_derived import GRAPH, edge_to, one_edge_tree

MATCHING = (JoinType.INNER, JoinType.SEMI)


def matched_tables(tree: JoinTree) -> set[str]:
    """The root and every table reached from it through INNER or SEMI edges."""
    reached, changed = {tree.root}, True
    while changed:
        changed = False
        for edge in tree.edges:
            if edge.parent_table in reached and edge.child_table not in reached:
                if edge.join_type in MATCHING:
                    reached.add(edge.child_table)
                    changed = True
    return reached


def need(edge: TreeEdge) -> int:
    """+1 if edge needs a matching row across it, -1 if it needs none, else 0."""
    if edge.join_type in MATCHING:
        return 1
    return -1 if edge.join_type is JoinType.ANTI else 0


def edge_between(tree: JoinTree, one: str, other: str) -> TreeEdge | None:
    """The tree edge joining two tables, or None."""
    for edge in tree.edges:
        if {edge.parent_table, edge.child_table} == {one, other}:
            return edge
    return None


def contradicts(graph: Graph, tree: JoinTree, summary: str) -> bool:
    """True when the summary and its source disagree in tree (module docstring)."""
    source = graph.get_node(summary).derived_from
    summary_edge = next(
        e for e in tree.edges if summary in (e.child_table, e.parent_table)
    )
    table = ({summary_edge.parent_table, summary_edge.child_table} - {summary}).pop()
    source_edge = edge_between(tree, source.source_table, table)
    if source_edge is None or table not in matched_tables(tree):
        return False
    key = referencing_side(graph, source_edge)
    if key != (source.source_table, (source.key_column,)):
        return False
    below = edges_below(tree, source.source_table, table)
    if need(source_edge) == -1 and not all(always_passes(graph, e) for e in below):
        return False
    return {need(summary_edge), need(source_edge)} == {1, -1}


def edges_below(tree: JoinTree, table: str, above: str) -> list[TreeEdge]:
    """Every tree edge on table's side of its edge to above."""
    reached, found, changed = {table}, [], True
    while changed:
        changed = False
        for edge in tree.edges:
            pair = {edge.parent_table, edge.child_table}
            if edge not in found and pair & reached and above not in pair:
                found.append(edge)
                reached |= pair
                changed = True
    return found


def always_passes(graph: Graph, tree_edge: TreeEdge) -> bool:
    """True for an INNER or SEMI join along a NOT NULL key held by its parent."""
    edge = graph_edge(graph, tree_edge)
    return (
        tree_edge.join_type in MATCHING
        and edge.edge_type == EdgeType.FORWARD
        and not edge.nullable
    )


def is_always_empty(graph: Graph, tree: JoinTree) -> bool:
    """True when any derived node of tree contradicts its source."""
    summaries = [t for t in tree.tables if graph.get_node(t).is_derived]
    return any(contradicts(graph, tree, summary) for summary in summaries)


def tree_of(*edges: tuple[str, str, JoinType]) -> JoinTree:
    """A customer-rooted tree of GRAPH from (parent, child, join type) edges."""
    tree_edges = tuple(edge_to(GRAPH, *edge) for edge in edges)
    tables = ("customer", *(child for _, child, _ in edges))
    return JoinTree("customer", tables, tree_edges, graph=GRAPH)


SUMMARY, ORDERS = "orders_by_customer", "orders"


def test_inner_summary_with_anti_source_is_always_empty() -> None:
    tree = tree_of(
        ("customer", SUMMARY, JoinType.INNER), ("customer", ORDERS, JoinType.ANTI)
    )
    assert is_always_empty(GRAPH, tree)


def test_anti_summary_with_semi_source_is_always_empty() -> None:
    tree = tree_of(
        ("customer", SUMMARY, JoinType.ANTI), ("customer", ORDERS, JoinType.SEMI)
    )
    assert is_always_empty(GRAPH, tree)


def test_agreeing_or_left_joins_are_not_empty() -> None:
    for summary_type, source_type in [
        (JoinType.INNER, JoinType.SEMI),
        (JoinType.LEFT, JoinType.ANTI),
        (JoinType.INNER, JoinType.LEFT),
    ]:
        tree = tree_of(
            ("customer", SUMMARY, summary_type), ("customer", ORDERS, source_type)
        )
        assert not is_always_empty(GRAPH, tree), (summary_type, source_type)


def test_anti_source_with_a_subtree_is_not_empty() -> None:
    tree = tree_of(
        ("customer", SUMMARY, JoinType.INNER),
        ("customer", ORDERS, JoinType.ANTI),
        ("orders", "order_items", JoinType.INNER),
    )
    assert not is_always_empty(GRAPH, tree)


def test_a_tree_without_its_source_is_not_empty() -> None:
    assert not is_always_empty(GRAPH, one_edge_tree(GRAPH, SUMMARY))
    assert not is_always_empty(GRAPH, one_edge_tree(GRAPH, ORDERS, JoinType.ANTI))


def test_the_reference_agrees_with_contradicts_its_source() -> None:
    trees = find_all_join_variants(GRAPH, 4)
    reference = [is_always_empty(GRAPH, tree) for tree in trees]
    production = [contradicts_its_source(GRAPH, tree) for tree in trees]
    assert reference == production
    assert sum(production) > 0
