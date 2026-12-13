"""Brute-force reference counts for ANT-90, written only for the tests.

They restate the rules with plain loops and reuse none of the production
shape or value-slot code. The shape count is the M2.10 brute force
(test_aggregation_report_postgres) with one more rule: a join along a
foreign key that is its table's whole primary key is one-to-one, so it
repeats no row. A derived node's key is its primary key.
"""

from collections import Counter
from itertools import combinations

from brutal_sql.flow.test_aggregation_report_postgres import (
    GROUPABLE,
    Column,
    Item,
    foreign_key_columns,
    graph_edge,
    outputs_of,
    repeated_by_paths,
    tally,
)
from brutal_sql.graph import EdgeType, Graph, JoinTree, JoinType, TreeEdge
from brutal_sql.sentences.test_derived import GRAPH, one_edge_tree


def referencing_side(graph: Graph, tree_edge: TreeEdge) -> tuple[str, tuple]:
    """The table holding the edge's foreign key, and the key's columns."""
    edge = graph_edge(graph, tree_edge)
    if edge.edge_type == EdgeType.FORWARD:
        return tree_edge.parent_table, tuple(edge.source_fields)
    return tree_edge.child_table, tuple(edge.target_fields)


def many_steps(graph: Graph, joins: list[TreeEdge]) -> set[tuple[str, str]]:
    """(one, many) steps of every join that is not one-to-one."""
    steps = set()
    for tree_edge in joins:
        table, columns = referencing_side(graph, tree_edge)
        if graph.get_node(table).primary_key == columns:
            continue
        other = ({tree_edge.parent_table, tree_edge.child_table} - {table}).pop()
        steps.add((other, table))
    return steps


def tree_parts(
    graph: Graph, tree: JoinTree
) -> tuple[list[Column], list[Item], list[Item]]:
    """Groupable columns, fan-out-safe measures and key counts of one tree."""
    outputs = outputs_of(tree)
    joins = [e for e in tree.edges if {e.parent_table, e.child_table} <= outputs]
    steps, keys = many_steps(graph, joins), foreign_key_columns(graph, joins)
    groups: list[Column] = []
    measures: list[Item] = []
    counts: list[Item] = []
    for table in sorted(outputs):
        node = graph.get_node(table)
        safe = not repeated_by_paths(steps, joins, table)
        for attribute in node.attributes:
            role, column = attribute.role.value, (table, attribute.name)
            if role in GROUPABLE and column not in keys:
                groups.append(column)
            if role == "measure" and safe:
                measures.append(("slot", table, attribute.name))
            if node.primary_key == (attribute.name,) and role == "key":
                counts.append(("count", table, attribute.name))
    return groups, measures, counts


def brute_force_shapes(
    graph: Graph, tree: JoinTree, cap_groupby: int, cap_aggs: int
) -> int:
    """Count one tree's aggregation shapes by plain combination loops."""
    groups, measures, counts = tree_parts(graph, tree)
    found: Counter[str] = Counter()
    for group_size in range(cap_groupby + 1):
        for group in combinations(groups, group_size):
            for item_size in range(cap_aggs + 1):
                for chosen in combinations(measures + counts, item_size):
                    tally(found, group, chosen)
    return found["shapes"]


def brute_force_value_slots(graph: Graph, tree: JoinTree, derived: set[str]) -> int:
    """Measure columns of each derived child of a SEMI edge from an output table."""
    outputs = outputs_of(tree)
    return sum(
        sum(1 for a in graph.get_node(e.child_table).attributes if a.role == "measure")
        for e in tree.edges
        if e.join_type is JoinType.SEMI
        and e.child_table in derived
        and e.parent_table in outputs
    )


DERIVED = {"orders_by_customer", "complaints_by_customer"}


def test_a_summary_join_is_one_to_one() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer")
    groups, measures, counts = tree_parts(GRAPH, tree)
    assert ("slot", "orders_by_customer", "count_orders") in measures
    assert ("count", "orders_by_customer", "customer_id") in counts
    assert ("orders_by_customer", "customer_id") not in groups


def test_a_plain_backward_join_repeats_the_one_side() -> None:
    tree = one_edge_tree(GRAPH, "orders")
    customer = GRAPH.get_node("customer")
    assert many_steps(GRAPH, list(tree.edges)) == {("customer", "orders")}
    assert customer.primary_key == ("id",)


def test_value_slots_count_only_outer_semi_edges_to_summaries() -> None:
    semi = one_edge_tree(GRAPH, "orders_by_customer", JoinType.SEMI)
    inner = one_edge_tree(GRAPH, "orders_by_customer")
    plain_semi = one_edge_tree(GRAPH, "orders", JoinType.SEMI)
    assert brute_force_value_slots(GRAPH, semi, DERIVED) == 1
    assert brute_force_value_slots(GRAPH, inner, DERIVED) == 0
    assert brute_force_value_slots(GRAPH, plain_semi, DERIVED) == 0
