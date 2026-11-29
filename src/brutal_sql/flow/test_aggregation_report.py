"""Tests for the aggregation count report on a hand-built graph (no database)."""

import pytest

from brutal_sql.flow import (
    AggregationCountRow,
    count_aggregation_shapes,
    format_aggregation_counts,
    generate_schema_aggregation_shapes,
)
from brutal_sql.flow.test_aggregation_shapes import keyed_graph
from brutal_sql.flow.test_size_estimate import wide_graph
from brutal_sql.graph import GraphError


def test_one_table_row_counts_every_part() -> None:
    (row,) = count_aggregation_shapes(wide_graph(), 1, 1, 1)
    # 13 group choices x 12 item choices = 156, minus the empty shape and
    # GROUP BY id with COUNT(DISTINCT id); 13 x 10 have a slot, 13 - 1 a count
    assert row == AggregationCountRow(1, 154, 143, 130, 12, 156)


def test_rows_add_up_to_the_schema_shapes() -> None:
    graph = keyed_graph()
    rows = count_aggregation_shapes(graph, 3, 1, 2)
    assert [row.tables for row in rows] == [1, 2, 3]
    shapes = generate_schema_aggregation_shapes(graph, 3, 1, 2)
    assert sum(row.shapes for row in rows) == len(shapes)
    assert all(row.estimate >= row.shapes for row in rows)


def test_format_has_a_header_rows_and_a_total() -> None:
    rows = [
        AggregationCountRow(1, 3, 2, 1, 1, 4),
        AggregationCountRow(2, 5, 4, 2, 3, 9),
    ]
    lines = format_aggregation_counts(rows).split("\n")
    assert lines[0].split() == "Tables Shapes GROUP BY AGG slots COUNT Estimate".split()
    assert lines[1].split() == ["1", "3", "2", "1", "1", "4"]
    assert lines[-1].split() == ["All", "8", "6", "3", "4", "13"]


def test_format_of_no_rows_is_a_zero_total() -> None:
    assert format_aggregation_counts([]).split("\n")[-1].split() == ["All"] + ["0"] * 5


@pytest.mark.parametrize(
    ("max_tables", "max_groupby", "max_aggs"), [(0, 1, 1), (1, -1, 1), (1, 1, 1.5)]
)
def test_bad_caps_are_rejected(
    max_tables: object, max_groupby: object, max_aggs: object
) -> None:
    with pytest.raises(GraphError):
        count_aggregation_shapes(
            wide_graph(), max_tables, max_groupby, max_aggs  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("max_tables", [1.5, "2", None, True])
def test_a_non_integer_max_tables_is_a_graph_error(max_tables: object) -> None:
    with pytest.raises(GraphError, match="max_tables"):
        count_aggregation_shapes(wide_graph(), max_tables, 1, 1)  # type: ignore
