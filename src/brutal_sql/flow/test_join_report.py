"""Unit tests for the join tree count report (no database)."""

import pytest

from brutal_sql.flow import (
    JoinCountRow,
    count_join_trees,
    find_all_join_variants,
    format_join_counts,
)
from brutal_sql.graph import GraphError
from brutal_sql.graph.test_join_tree import make_graph


def test_one_row_per_size_up_to_max_tables() -> None:
    rows = count_join_trees(make_graph(), 3)
    assert [row.tables for row in rows] == [1, 2, 3]
    assert rows[0] == JoinCountRow(1, total=4, inner_only=4)


def test_totals_match_the_distinct_trees() -> None:
    graph = make_graph()
    rows = count_join_trees(graph, 4)
    assert sum(row.total for row in rows) == len(find_all_join_variants(graph, 4))
    for row in rows:
        assert row.inner_only <= row.total
        assert max(row.with_left, row.with_anti, row.with_semi) <= row.total


def test_two_table_row_counts_each_type() -> None:
    row = count_join_trees(make_graph(), 2)[1]
    # 3 foreign keys: each gives 1 inner tree; LEFT/ANTI/SEMI only where eligible.
    assert row.inner_only == 3
    assert row.total == row.inner_only + row.with_left + row.with_anti + row.with_semi


def test_format_gives_a_header_a_line_per_row_and_a_total() -> None:
    rows = [JoinCountRow(1, 5, 5), JoinCountRow(2, 23, 5, 6, 6, 6)]
    lines = format_join_counts(rows).split("\n")
    assert lines[0].split() == [
        "n",
        "Total",
        "Inner",
        "only",
        "With",
        "LEFT",
        "With",
        "ANTI",
        "With",
        "SEMI",
    ]
    assert lines[1].split() == ["1", "5", "5", "0", "0", "0"]
    assert lines[2].split() == ["2", "23", "5", "6", "6", "6"]
    assert lines[3].split() == ["All", "28"]


def test_format_of_no_rows_has_a_zero_total() -> None:
    assert format_join_counts([]).split("\n")[-1].split() == ["All", "0"]


@pytest.mark.parametrize("bad_value", [0, -1, 1.5, "5", None])
def test_bad_max_tables_raises(bad_value: object) -> None:
    with pytest.raises(GraphError, match="max_tables"):
        count_join_trees(make_graph(), bad_value)  # type: ignore[arg-type]
