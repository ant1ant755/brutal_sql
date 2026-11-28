"""Unit tests for SQL built from inner join trees (no database)."""

import pytest

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TreeEdge,
    find_spanning_trees,
)
from brutal_sql.graph.test_join_tree import ORDERS_CUSTOMER, make_graph
from brutal_sql.graph.test_mirror_join_trees import MANAGER_KEY, make_staff_graph
from brutal_sql.graph.test_schema_graph import make_unlinked_graph
from brutal_sql.sql import SqlBuildError, build_join_sql, quote_identifier


def make_lines_graph() -> Graph:
    """shipments(order_id, line_no) -> order_lines(order_id, line_no)."""
    lines = EntityNode(
        "order_lines",
        [EntityAttribute(c, c) for c in ("order_id", "line_no", "sku")],
    )
    shipments = EntityNode(
        "shipments",
        [EntityAttribute(c, c) for c in ("id", "order_id", "line_no")],
    )
    graph = Graph("lines", [lines, shipments])
    graph.add_composite_foreign_key(
        "shipments",
        ["order_id", "line_no"],
        "order_lines",
        ["order_id", "line_no"],
        "ships",
        "shipped by",
        edge_id="shipments_line_fkey",
    )
    return graph


def test_one_table_tree_selects_every_column_from_the_schema_table() -> None:
    graph = make_graph()
    tree = JoinTree("products", ("products",), (), graph=graph)
    assert build_join_sql(graph, tree) == (
        'SELECT "products"."id", "products"."name", "products"."price"\n'
        'FROM "shop"."products" AS "products"'
    )


def test_join_walks_outward_from_the_root() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    lines = build_join_sql(graph, tree).split("\n")
    assert lines[1] == 'FROM "shop"."customers" AS "customers"'
    assert lines[2] == (
        'JOIN "shop"."orders" AS "orders" '
        'ON "orders"."customer_id" = "customers"."id"'
    )
    assert lines[3] == (
        'JOIN "shop"."order_items" AS "order_items" '
        'ON "order_items"."order_id" = "orders"."id"'
    )


def test_branching_tree_joins_each_child_of_the_root() -> None:
    graph = make_graph()
    edges = (
        TreeEdge(ORDERS_CUSTOMER, "orders", "customers"),
        TreeEdge("order_items_order_id_fkey", "orders", "order_items"),
    )
    tree = JoinTree(
        "orders", ("orders", "customers", "order_items"), edges, graph=graph
    )
    sql = build_join_sql(graph, tree)
    assert sql.count("\nJOIN ") == 2
    assert 'JOIN "shop"."customers" AS "customers" ON "customers"."id" = ' in sql


def test_composite_edge_joins_on_every_column_pair() -> None:
    graph = make_lines_graph()
    tree = find_spanning_trees(graph, ["order_lines", "shipments"])[0]
    assert build_join_sql(graph, tree).endswith(
        'ON "shipments"."order_id" = "order_lines"."order_id" '
        'AND "shipments"."line_no" = "order_lines"."line_no"'
    )


def test_mirror_is_a_derived_table_of_referenced_rows() -> None:
    graph = make_staff_graph()
    tree = find_spanning_trees(graph, ["employee", "managers"])[0]
    sql = build_join_sql(graph, tree)
    assert (
        'JOIN (SELECT DISTINCT m."id" AS "id", m."name" AS "name" '
        'FROM "staff"."employee" AS e JOIN "staff"."employee" AS m '
        'ON e."manager_id" = m."id") AS "managers" '
        'ON "managers"."id" = "employee"."manager_id"'
    ) in sql


def test_same_tree_gives_identical_text() -> None:
    graph = make_graph()
    tree = find_spanning_trees(graph, ["customers", "orders", "order_items"])[0]
    assert build_join_sql(graph, tree) == build_join_sql(graph, tree)


def test_edge_not_in_the_graph_raises_before_building() -> None:
    tree = JoinTree(
        "orders",
        ("orders", "customers"),
        (TreeEdge(ORDERS_CUSTOMER, "orders", "customers"),),
        graph=make_graph(),
    )
    other_graph = make_unlinked_graph()
    with pytest.raises(JoinTreeError, match="unknown edge_id"):
        build_join_sql(other_graph, tree)


def test_join_type_not_supported_yet_is_rejected() -> None:
    # SEMI is the last join type to get SQL in M1 (ANT-34), which will replace
    # this test when it adds SEMI support.
    graph = make_staff_graph()
    edge = TreeEdge(MANAGER_KEY, "employee", "managers", JoinType.SEMI, wrapped=True)
    tree = JoinTree("employee", ("employee", "managers"), (edge,), graph=graph)
    with pytest.raises(SqlBuildError, match="not supported"):
        build_join_sql(graph, tree)


def test_non_tree_is_rejected() -> None:
    with pytest.raises(SqlBuildError, match="not a JoinTree"):
        build_join_sql(make_graph(), "orders")  # type: ignore[arg-type]


def test_quote_identifier_doubles_inner_quotes() -> None:
    assert quote_identifier('odd"name') == '"odd""name"'
    assert quote_identifier("orders") == '"orders"'


@pytest.mark.parametrize("bad_name", ["", None, 3])
def test_quote_identifier_rejects_empty_or_non_text(bad_name: object) -> None:
    with pytest.raises(SqlBuildError, match="identifier"):
        quote_identifier(bad_name)  # type: ignore[arg-type]
