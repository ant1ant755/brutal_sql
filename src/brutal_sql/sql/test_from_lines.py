"""Tests for build_from_lines, the FROM part shared by the SQL builders."""

import pytest

from brutal_sql.graph import JoinType, TreeEdge, find_spanning_trees
from brutal_sql.graph.join_tree import JoinTree
from brutal_sql.graph.test_join_tree import ITEMS_ORDER, make_graph
from brutal_sql.sql import SqlBuildError, build_from_lines, build_join_sql


def test_from_lines_are_the_join_sql_without_its_select() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    lines = build_from_lines(graph, tree)
    assert lines[0].startswith("FROM ")
    assert lines == build_join_sql(graph, tree).split("\n")[1:]


def test_from_lines_end_with_the_exists_filter() -> None:
    graph = make_graph()
    edge = TreeEdge(ITEMS_ORDER, "orders", "order_items", JoinType.SEMI, wrapped=True)
    tree = JoinTree("orders", ("orders", "order_items"), (edge,), graph=graph)
    assert build_from_lines(graph, tree)[-1].startswith("WHERE EXISTS (")


def test_from_lines_reject_a_non_tree() -> None:
    with pytest.raises(SqlBuildError, match="not a JoinTree"):
        build_from_lines(make_graph(), "orders")  # type: ignore[arg-type]
