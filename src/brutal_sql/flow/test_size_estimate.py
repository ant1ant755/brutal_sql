"""Tests for the size estimate and the candidate limit (no database)."""

import pytest

from brutal_sql.flow import (
    MAX_CANDIDATES,
    CandidateLimitError,
    SizeEstimateRow,
    estimate_candidates,
    generate_schema_aggregation_shapes,
    schema_aggregation_shapes,
    shape_bound,
)
from brutal_sql.flow.size_estimate import estimate_trees
from brutal_sql.flow.test_aggregation_shapes import keyed_graph
from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    JoinTree,
    JoinTreeError,
)


def wide_graph() -> Graph:
    """One table: id (key, primary key), 11 categories and 10 measures."""
    attributes = [EntityAttribute("id", "id", ColumnRole.KEY)]
    attributes += [
        EntityAttribute(f"c{n}", f"c{n}", ColumnRole.CATEGORY) for n in range(11)
    ]
    attributes += [
        EntityAttribute(f"m{n}", f"m{n}", ColumnRole.MEASURE) for n in range(10)
    ]
    return Graph("s", [EntityNode("facts", attributes, primary_key=("id",))])


def test_the_ticket_bound_is_5293() -> None:
    graph = wide_graph()
    tree = JoinTree("facts", ("facts",), (), graph=graph)
    assert shape_bound(graph, tree, 2, 2) == (1 + 12 + 66) * (1 + 11 + 55) == 5293


def test_estimate_rows_per_tree_size() -> None:
    rows = estimate_candidates(wide_graph(), 1, 2, 2)
    assert rows == [SizeEstimateRow(1, 1, 5293)]
    assert rows[0].total == 5294


def test_the_estimate_is_at_least_the_real_count() -> None:
    graph = keyed_graph()
    rows = estimate_candidates(graph, 3, 1, 2)
    shapes = generate_schema_aggregation_shapes(graph, 3, 1, 2)
    assert sum(row.shape_bound for row in rows) >= len(shapes) > 0


def test_a_run_over_the_limit_raises_before_building_a_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def must_not_run(*args: object) -> None:
        raise AssertionError("a shape was built")

    monkeypatch.setattr(
        schema_aggregation_shapes, "generate_aggregation_shapes", must_not_run
    )
    with pytest.raises(CandidateLimitError, match="lower max_tables \\(1\\)"):
        generate_schema_aggregation_shapes(wide_graph(), 1, 2, 2, max_candidates=5293)


def test_a_run_at_the_limit_goes_ahead() -> None:
    # 1 join tree + (1 + 12) x (1 + 11) shapes = 157 candidates
    shapes = generate_schema_aggregation_shapes(
        wide_graph(), 1, 1, 1, max_candidates=157
    )
    assert shapes
    assert MAX_CANDIDATES == 1_000_000


@pytest.mark.parametrize("value", [0, -1, 1.5, "10", None, True])
def test_a_bad_max_candidates_is_rejected(value: object) -> None:
    with pytest.raises(GraphError, match="max_candidates must be an integer"):
        generate_schema_aggregation_shapes(
            wide_graph(), 1, 1, 1, max_candidates=value  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(("max_groupby", "max_aggs"), [(-1, 1), (1, 1.5)])
def test_bad_caps_are_rejected(max_groupby: object, max_aggs: object) -> None:
    with pytest.raises(GraphError, match="must be an integer"):
        estimate_candidates(wide_graph(), 1, max_groupby, max_aggs)  # type: ignore


def test_a_non_tree_is_rejected() -> None:
    with pytest.raises(JoinTreeError, match="not a JoinTree"):
        shape_bound(wide_graph(), "facts", 1, 1)  # type: ignore[arg-type]


def test_one_below_the_estimate_raises() -> None:
    with pytest.raises(CandidateLimitError, match="estimated 157 candidates"):
        generate_schema_aggregation_shapes(wide_graph(), 1, 1, 1, max_candidates=156)


def test_estimate_trees_of_no_trees_is_empty() -> None:
    assert estimate_trees(wide_graph(), [], 1, 1) == []


def test_estimate_trees_rejects_a_bad_cap() -> None:
    graph = wide_graph()
    tree = JoinTree("facts", ("facts",), (), graph=graph)
    with pytest.raises(GraphError, match="max_aggs must be an integer"):
        estimate_trees(graph, [tree], 1, -1)
