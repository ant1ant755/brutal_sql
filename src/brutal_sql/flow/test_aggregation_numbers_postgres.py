"""ANT-61: hand-picked aggregation shapes give the hand-written answers.

Each case finds its shape among the M2.07 shapes of its tree (so it is a
generated shape, not one built by hand), fills its slots, runs it, and
compares the rows with a hand-written query and with the known numbers from
the seeded joins_shop rows. Never skipped: start the database with
`docker compose up -d`.
"""

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Connection, create_engine, text

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import NamedShape, fetch_schema_graph, generate_aggregation_shapes
from brutal_sql.graph import Graph, JoinTree, find_spanning_trees
from brutal_sql.sql import build_aggregation_sql, fill_agg_slots

pytestmark = pytest.mark.postgres

Columns = tuple[tuple[str, str], ...]


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


@pytest.fixture
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return fetch_schema_graph(joins_shop_schema)


def tree_of(graph: Graph, *tables: str) -> JoinTree:
    """The INNER join tree over tables."""
    return find_spanning_trees(graph, list(tables))[0]


def generated(
    graph: Graph, tree: JoinTree, groups: Columns, slots: Columns, counts: Columns
) -> NamedShape:
    """The M2.07 shape of tree with exactly these parts."""
    for named in generate_aggregation_shapes(graph, tree, 2, 2):
        shape = named.shape
        parts = (
            tuple((c.table, c.column) for c in shape.group_columns),
            tuple((s.table, s.column) for s in shape.agg_slots),
            tuple((c.table, c.key_column) for c in shape.count_items),
        )
        if parts == (groups, slots, counts):
            return named
    raise AssertionError(f"no generated shape {groups} {slots} {counts} on {tree}")


def rows_of(connection: Connection, sql: str) -> list[tuple[Any, ...]]:
    """The rows of sql, sorted so order does not matter."""
    return sorted(tuple(row) for row in connection.execute(text(sql)))


def check(
    connection: Connection,
    graph: Graph,
    named: NamedShape,
    function: str,
    hand_sql: str,
) -> list[tuple[Any, ...]]:
    """Run the shape with function in every slot and the hand query.

    They must give the same rows; a shape without slots ignores function.
    """
    template = build_aggregation_sql(graph, named.shape)
    slots = {slot.slot_id: function for slot in named.shape.agg_slots}
    sql = fill_agg_slots(template, slots)
    got, want = rows_of(connection, sql), rows_of(connection, hand_sql)
    assert got == want, f"shape {named.shape_id}:\n{sql}\ngave {got}, want {want}"
    return got


def test_total_order_amount_per_country(connection: Connection, graph: Graph) -> None:
    named = generated(
        graph,
        tree_of(graph, "orders", "customer"),
        (("customer", "country"),),
        (("orders", "total_amount"),),
        (),
    )
    hand = """SELECT c.country, SUM(o.total_amount) FROM joins_shop.orders o
        JOIN joins_shop.customer c ON c.id = o.customer_id GROUP BY c.country"""
    rows = check(connection, graph, named, "SUM", hand)
    assert rows == [("DE", Decimal("0.00")), ("UK", Decimal("14.50"))]


def test_number_of_orders_per_customer(connection: Connection, graph: Graph) -> None:
    named = generated(
        graph,
        tree_of(graph, "customer", "orders"),
        (("customer", "name"),),
        (),
        (("orders", "id"),),
    )
    hand = """SELECT c.name, COUNT(DISTINCT o.id) FROM joins_shop.customer c
        JOIN joins_shop.orders o ON o.customer_id = c.id GROUP BY c.name"""
    assert check(connection, graph, named, "SUM", hand) == [("Alice", 2), ("Carol", 1)]


def test_average_quantity_per_product_category(
    connection: Connection, graph: Graph
) -> None:
    named = generated(
        graph,
        tree_of(graph, "products", "order_items"),
        (("products", "category"),),
        (("order_items", "quantity"),),
        (),
    )
    hand = """SELECT p.category, AVG(i.quantity) FROM joins_shop.products p
        JOIN joins_shop.order_items i ON i.product_id = p.id GROUP BY p.category"""
    rows = check(connection, graph, named, "AVG", hand)
    assert [(category, round(value, 4)) for category, value in rows] == [
        ("office", Decimal("2.6667"))
    ]


def test_orders_with_items_count_each_order_once(
    connection: Connection, graph: Graph
) -> None:
    tree = tree_of(graph, "orders", "order_items")
    shapes = generate_aggregation_shapes(graph, tree, 2, 2)
    assert not [n for n in shapes for s in n.shape.agg_slots if s.table == "orders"]
    named = generated(graph, tree, (), (), (("orders", "id"),))
    hand = """SELECT COUNT(DISTINCT o.id) FROM joins_shop.orders o
        JOIN joins_shop.order_items i ON i.order_id = o.id"""
    assert check(connection, graph, named, "SUM", hand) == [(2,)]
    joined_rows = rows_of(connection, hand.replace("COUNT(DISTINCT o.id)", "COUNT(*)"))
    assert joined_rows == [(3,)]


def test_items_quantity_per_order(connection: Connection, graph: Graph) -> None:
    named = generated(
        graph,
        tree_of(graph, "orders", "order_items"),
        (("orders", "id"),),
        (("order_items", "quantity"),),
        (),
    )
    hand = """SELECT o.id, SUM(i.quantity) FROM joins_shop.orders o
        JOIN joins_shop.order_items i ON i.order_id = o.id GROUP BY o.id"""
    assert check(connection, graph, named, "SUM", hand) == [(10, 3), (11, 5)]


def test_largest_order_as_a_single_total(connection: Connection, graph: Graph) -> None:
    named = generated(
        graph, tree_of(graph, "orders"), (), (("orders", "total_amount"),), ()
    )
    hand = "SELECT MAX(total_amount) FROM joins_shop.orders"
    assert check(connection, graph, named, "MAX", hand) == [(Decimal("7.50"),)]


def test_reports_per_manager_over_the_self_join(
    connection: Connection, graph: Graph
) -> None:
    named = generated(
        graph,
        tree_of(graph, "employee", "managers"),
        (("managers", "name"),),
        (),
        (("employee", "id"),),
    )
    hand = """SELECT m.name, COUNT(DISTINCT e.id) FROM joins_shop.employee e
        JOIN joins_shop.employee m ON m.id = e.manager_id GROUP BY m.name"""
    assert check(connection, graph, named, "SUM", hand) == [("Ada", 1), ("Grace", 1)]
