"""Definition of done for ANT-59: the aggregation count report on joins_shop.

The expected counts come from a brute force written only for this test: plain
loops over each tree's columns, its own walk for output tables and its own
path check for repeated rows, using none of the production shape code. The
two implementations check each other. Never skipped: start the database with
`docker compose up -d`.
"""

from collections import Counter
from itertools import combinations

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    AggregationCountRow,
    count_aggregation_shapes,
    find_all_join_variants,
    format_aggregation_counts,
)
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Edge, EdgeType, Graph, JoinTree, JoinType, TreeEdge

pytestmark = pytest.mark.postgres

GROUPABLE = {"key", "category", "date"}
Column = tuple[str, str]
Item = tuple[str, str, str]


def shop_without_staff(settings: ConnectionSettings) -> Graph:
    """Annotated joins_shop without employee and its managers mirror."""
    graph = annotated_shop(settings)
    graph.remove_node("managers")
    graph.remove_node("employee")
    return graph


def outputs_of(tree: JoinTree) -> set[str]:
    """Tables reached from the root without crossing ANTI or SEMI."""
    reached, changed = {tree.root}, True
    while changed:
        changed = False
        for edge in tree.edges:
            filtered = edge.join_type in (JoinType.ANTI, JoinType.SEMI)
            if edge.parent_table in reached and edge.child_table not in reached:
                if not filtered:
                    reached.add(edge.child_table)
                    changed = True
    return reached


def graph_edge(graph: Graph, tree_edge: TreeEdge) -> Edge:
    """The graph edge a tree edge follows, looked up on its parent."""
    for edge in graph.get_node(tree_edge.parent_table).edges:
        if (edge.edge_id, edge.target_table) == (
            tree_edge.edge_id,
            tree_edge.child_table,
        ):
            return edge
    raise AssertionError(f"no graph edge for {tree_edge}")


def one_side_steps(graph: Graph, joins: list[TreeEdge]) -> set[tuple[str, str]]:
    """(from, to) steps that go from a key's referenced side to its referencing side."""
    steps = set()
    for tree_edge in joins:
        forward = graph_edge(graph, tree_edge).edge_type == EdgeType.FORWARD
        parent, child = tree_edge.parent_table, tree_edge.child_table
        steps.add((child, parent) if forward else (parent, child))
    return steps


def repeated_by_paths(
    steps: set[tuple[str, str]], joins: list[TreeEdge], start: str
) -> bool:
    """Whether any path from start to another table takes a one-to-many step."""
    neighbours: dict[str, set[str]] = {}
    for edge in joins:
        neighbours.setdefault(edge.parent_table, set()).add(edge.child_table)
        neighbours.setdefault(edge.child_table, set()).add(edge.parent_table)
    stack, seen = [start], {start}
    while stack:
        table = stack.pop()
        for other in neighbours.get(table, set()) - seen:
            seen.add(other)
            if (table, other) in steps:
                return True
            stack.append(other)
    return False


def foreign_key_columns(graph: Graph, joins: list[TreeEdge]) -> set[tuple[str, str]]:
    """The key columns of every join between two output tables.

    This rule is restated from the M2.03 ticket (a forward edge holds the key
    on its parent, a backward edge on its child), not re-derived.
    """
    columns = set()
    for tree_edge in joins:
        edge = graph_edge(graph, tree_edge)
        if edge.edge_type == EdgeType.FORWARD:
            columns |= {(tree_edge.parent_table, c) for c in edge.source_fields}
        else:
            columns |= {(tree_edge.child_table, c) for c in edge.target_fields}
    return columns


def tree_parts(
    graph: Graph, tree: JoinTree
) -> tuple[list[Column], list[Item], list[Item]]:
    """Groupable columns, measures and distinct-key counts of one tree."""
    outputs = outputs_of(tree)
    joins = [e for e in tree.edges if {e.parent_table, e.child_table} <= outputs]
    steps, fks = one_side_steps(graph, joins), foreign_key_columns(graph, joins)
    groups: list[Column] = []
    measures: list[Item] = []
    counts: list[Item] = []
    for table in sorted(outputs):
        node = graph.get_node(table)
        safe = not repeated_by_paths(steps, joins, table)
        for attribute in node.attributes:
            role, column = attribute.role.value, (table, attribute.name)
            if role in GROUPABLE and column not in fks:
                groups.append(column)
            if role == "measure" and safe:
                measures.append(("slot", table, attribute.name))
            if node.primary_key == (attribute.name,) and role == "key":
                counts.append(("count", table, attribute.name))
    return groups, measures, counts


def tally(
    found: Counter[str], group: tuple[Column, ...], chosen: tuple[Item, ...]
) -> None:
    """Add one combination to found, unless it is empty or counts a group key."""
    counted = {(table, column) for kind, table, column in chosen if kind == "count"}
    if not (group or chosen) or counted & set(group):
        return
    found["shapes"] += 1
    found["with_group_by"] += bool(group)
    found["with_agg_slots"] += any(item[0] == "slot" for item in chosen)
    found["with_count"] += bool(counted)


def brute_force_counts(
    graph: Graph, tree: JoinTree, cap_groupby: int, cap_aggs: int
) -> Counter[str]:
    """Count one tree's shapes by plain combination loops."""
    groups, measures, counts = tree_parts(graph, tree)
    found: Counter[str] = Counter()
    for group_size in range(cap_groupby + 1):
        for group in combinations(groups, group_size):
            for item_size in range(cap_aggs + 1):
                for chosen in combinations(measures + counts, item_size):
                    tally(found, group, chosen)
    return found


def test_the_report_equals_the_brute_force(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = shop_without_staff(joins_shop_schema)
    rows = count_aggregation_shapes(graph, 5, 2, 2)
    expected: dict[int, Counter[str]] = {}
    for tree in find_all_join_variants(graph, 5):
        counts = brute_force_counts(graph, tree, 2, 2)
        expected.setdefault(len(tree.tables), Counter()).update(counts)
    keys = ("shapes", "with_group_by", "with_agg_slots", "with_count")
    for row in rows:
        got = (row.shapes, row.with_group_by, row.with_agg_slots, row.with_count)
        assert got == tuple(expected[row.tables][key] for key in keys)


def test_the_estimate_is_never_below_the_real_count(
    joins_shop_schema: ConnectionSettings,
) -> None:
    rows = count_aggregation_shapes(shop_without_staff(joins_shop_schema), 5, 2, 2)
    assert all(row.estimate >= row.shapes > 0 for row in rows)
    header, *_, total = format_aggregation_counts(rows).split("\n")
    assert header.split() == "Tables Shapes GROUP BY AGG slots COUNT Estimate".split()
    assert total.split() == "All 80606 78445 7834 68552 213606".split()


def test_the_recorded_numbers(joins_shop_schema: ConnectionSettings) -> None:
    rows = count_aggregation_shapes(shop_without_staff(joins_shop_schema), 5, 2, 2)
    assert rows == RECORDED


RECORDED = [
    AggregationCountRow(1, 90, 79, 33, 35, 120),
    AggregationCountRow(2, 1012, 937, 294, 599, 1834),
    AggregationCountRow(3, 7441, 7105, 1231, 5510, 16272),
    AggregationCountRow(4, 27669, 26838, 3154, 22990, 70694),
    AggregationCountRow(5, 44394, 43486, 3122, 39418, 124686),
]
