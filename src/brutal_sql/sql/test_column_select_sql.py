"""Tests for build_join_sql_for_columns (ANT-68) on a hand-built graph."""

import pytest

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TableColumn,
    TreeEdge,
)
from brutal_sql.sql import SqlBuildError, build_join_sql, build_join_sql_for_columns

ORDERS_CUSTOMER = "orders_customer_id_fkey"


def make_graph() -> Graph:
    def node(table: str, columns: list[str]) -> EntityNode:
        return EntityNode(table, [EntityAttribute(c, c) for c in columns])

    graph = Graph(
        "shop",
        [node("customer", ["id", "name"]), node("orders", ["id", "customer_id"])],
    )
    graph.add_foreign_key(
        "orders", "customer_id", "customer", "id", "placed by", "placed",
        edge_id=ORDERS_CUSTOMER,
    )  # fmt: skip
    return graph


GRAPH = make_graph()


def tree(join_type: JoinType) -> JoinTree:
    wrapped = join_type is JoinType.ANTI
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", join_type, wrapped)
    return JoinTree("customer", ("customer", "orders"), (edge,), graph=GRAPH)


def test_selects_exactly_the_given_columns_in_order() -> None:
    columns = [TableColumn("customer", "name"), TableColumn("customer", "id")]
    sql = build_join_sql_for_columns(GRAPH, tree(JoinType.ANTI), columns)
    assert sql.split("\n")[0] == 'SELECT "customer"."name", "customer"."id"'


def test_keeps_the_from_and_where_lines_of_build_join_sql() -> None:
    anti = tree(JoinType.ANTI)
    sql = build_join_sql_for_columns(GRAPH, anti, [TableColumn("customer", "id")])
    assert sql.split("\n")[1:] == build_join_sql(GRAPH, anti).split("\n")[1:]


def test_columns_of_an_inner_child_can_be_selected() -> None:
    columns = [TableColumn("orders", "id")]
    sql = build_join_sql_for_columns(GRAPH, tree(JoinType.INNER), columns)
    assert sql.startswith('SELECT "orders"."id"\nFROM')


def test_a_column_inside_an_anti_branch_raises() -> None:
    with pytest.raises(SqlBuildError, match="output table"):
        build_join_sql_for_columns(
            GRAPH, tree(JoinType.ANTI), [TableColumn("orders", "id")]
        )


@pytest.mark.parametrize(
    "columns, message",
    [
        ([], "at least one"),
        ("customer.id", "sequence"),
        (None, "sequence"),
        ([("customer", "id", "x")], "TableColumn"),
        ([TableColumn("customer", "nope")], "no column"),
        ([TableColumn("customer", "id")] * 2, "repeat"),
    ],
)
def test_bad_columns_raise(columns: object, message: str) -> None:
    with pytest.raises(SqlBuildError, match=message):
        build_join_sql_for_columns(
            GRAPH, tree(JoinType.INNER), columns  # type: ignore[arg-type]
        )


def test_a_tree_that_is_not_in_the_graph_raises() -> None:
    other = Graph("shop", [EntityNode("customer", [EntityAttribute("id", "id")])])
    with pytest.raises(JoinTreeError):
        build_join_sql_for_columns(
            other, tree(JoinType.INNER), [TableColumn("customer", "id")]
        )
