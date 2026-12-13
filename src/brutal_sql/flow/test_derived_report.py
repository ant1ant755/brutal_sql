"""Tests for the M4 count report and the derived-run defaults, no database."""

import pytest

from brutal_sql.flow.derived_defaults import (
    DERIVED_DEFAULT_CAPS,
    DERIVED_NODE_MAX_AGGS,
    extend_with_derived_nodes,
)
from brutal_sql.flow.derived_report import (
    DerivedCountReport,
    DerivedCountRow,
    count_derived_candidates,
    format_derived_counts,
)
from brutal_sql.flow.size_estimate import MAX_CANDIDATES
from brutal_sql.graph import Graph, GraphError
from brutal_sql.graph.test_mirror import employee_node, managers_node
from brutal_sql.sentences.test_derived import GRAPH, base_shop


def staff() -> Graph:
    """employee with its managers mirror: one self-reference, no derived node."""
    return Graph("staff", [employee_node(), managers_node()])


def test_two_table_trees_of_the_derived_shop() -> None:
    report = count_derived_candidates(GRAPH, 2, 1, 1)
    assert report.derived_nodes == 4
    assert report.recursive_templates == 0
    one, two = report.rows
    assert one == DerivedCountRow(1)
    assert (two.derived_trees, two.value_slot_variants) == (16, 4)
    assert two.estimate >= two.shapes > 0


def test_a_lone_derived_node_is_never_a_tree() -> None:
    report = count_derived_candidates(GRAPH, 1, 2, 2)
    assert report.rows == [DerivedCountRow(1)]


def test_base_graph_has_no_derived_counts() -> None:
    report = count_derived_candidates(base_shop(), 3, 2, 2)
    assert report.derived_nodes == 0
    assert all(row.cells()[1:] == (0, 0, 0, 0) for row in report.rows)


def test_each_mirror_gives_two_recursive_templates() -> None:
    report = count_derived_candidates(staff(), 2, 1, 1)
    assert (report.derived_nodes, report.recursive_templates) == (0, 2)


def test_format_lists_totals_then_the_table() -> None:
    report = DerivedCountReport(
        3, 2, [DerivedCountRow(1), DerivedCountRow(2, 5, 40, 3, 60)]
    )
    lines = format_derived_counts(report).split("\n")
    assert lines[:2] == ["Derived nodes: 3", "Recursive templates: 2"]
    assert (
        lines[2].split() == "Tables Derived trees Shapes Value slots Estimate".split()
    )
    assert lines[-1].split() == ["All", "5", "40", "3", "60"]


@pytest.mark.parametrize("graph", [None, "shop", base_shop])
def test_report_rejects_a_non_graph(graph: object) -> None:
    with pytest.raises(GraphError, match="not a Graph"):
        count_derived_candidates(graph, 2, 1, 1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("max_tables", "max_groupby", "max_aggs"),
    [
        (0, 1, 1),
        (1.5, 1, 1),
        ("2", 1, 1),
        (True, 1, 1),
        (2, -1, 1),
        (2, 1, -1),
        (2, True, 1),
        (2, 1, 1.5),
    ],
)
def test_report_rejects_bad_caps(
    max_tables: int, max_groupby: int, max_aggs: int
) -> None:
    with pytest.raises(GraphError):
        count_derived_candidates(GRAPH, max_tables, max_groupby, max_aggs)


def test_derived_defaults() -> None:
    assert DERIVED_NODE_MAX_AGGS == 1
    assert DERIVED_DEFAULT_CAPS == (4, 2, 2, 2, MAX_CANDIDATES)


def test_extend_with_derived_nodes_copies_the_graph() -> None:
    base = base_shop()
    extended = extend_with_derived_nodes(base)
    assert sum(node.is_derived for node in extended.nodes) == 4
    assert not any(node.is_derived for node in base.nodes)


def test_extend_with_derived_nodes_rejects_a_non_graph() -> None:
    with pytest.raises(GraphError, match="not a Graph"):
        extend_with_derived_nodes("shop")  # type: ignore[arg-type]


def test_format_of_a_report_without_rows_shows_zero_totals() -> None:
    lines = format_derived_counts(DerivedCountReport(0, 0)).split("\n")
    assert lines[-1].split() == ["All", "0", "0", "0", "0"]
