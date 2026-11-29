"""Definition of done for ANT-57 on joins_shop.

Never skipped: start the database with `docker compose up -d`.
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import Connection, create_engine, text

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    fetch_schema_graph,
    find_all_join_variants,
    generate_aggregation_shapes,
)
from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    CountItem,
    Graph,
    JoinTree,
    TreeEdge,
)
from brutal_sql.sql import build_aggregation_sql, fill_agg_slots

pytestmark = pytest.mark.postgres

TICKET_EXAMPLE = (
    'SELECT "customer"."country", {agg1}("orders"."total_amount") AS "agg1", '
    'COUNT(DISTINCT "orders"."id") AS "count_orders"\n'
    'FROM "joins_shop"."orders" AS "orders"\n'
    'JOIN "joins_shop"."customer" AS "customer" '
    'ON "customer"."id" = "orders"."customer_id"\n'
    'GROUP BY "customer"."country"'
)


@pytest.fixture
def connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    engine = create_engine(joins_shop_schema.to_sqlalchemy_url())
    try:
        with engine.connect() as open_connection:
            yield open_connection
    finally:
        engine.dispose()


def orders_customer(graph: Graph) -> JoinTree:
    """orders JOIN customer, rooted at orders as in the ticket example."""
    edge = TreeEdge("orders_customer_id_fkey", "orders", "customer")
    return JoinTree("orders", ("orders", "customer"), (edge,), graph=graph)


def with_sum(template: str) -> str:
    slots = {slot: "SUM" for slot in ("agg1", "agg2") if "{" + slot + "}" in template}
    return fill_agg_slots(template, slots)


def test_the_ticket_example(joins_shop_schema: ConnectionSettings) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    shape = AggregationShape(
        orders_customer(graph),
        (("customer", "country"),),
        (AggSlot("agg1", "orders", "total_amount"),),
        (CountItem("orders", "id"),),
        graph=graph,
    )
    assert build_aggregation_sql(graph, shape) == TICKET_EXAMPLE


def test_the_example_gives_the_right_numbers(connection: Connection) -> None:
    rows = connection.execute(text(fill_agg_slots(TICKET_EXAMPLE, {"agg1": "SUM"})))
    assert sorted(tuple(row) for row in rows) == [
        ("DE", Decimal("0.00"), 1),
        ("UK", Decimal("14.50"), 2),
    ]


def test_every_shape_runs_with_sum_in_every_slot(
    joins_shop_schema: ConnectionSettings, connection: Connection
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    ran = 0
    for tree in find_all_join_variants(graph, 3):
        for named in generate_aggregation_shapes(graph, tree, 1, 2):
            sql = with_sum(build_aggregation_sql(graph, named.shape))
            connection.execute(text(sql)).fetchall()
            ran += 1
    assert ran > 1000


def test_no_group_by_gives_one_row(
    joins_shop_schema: ConnectionSettings, connection: Connection
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    shape = AggregationShape(
        orders_customer(graph),
        (),
        (AggSlot("agg1", "orders", "total_amount"),),
        (CountItem("customer", "id"),),
        graph=graph,
    )
    sql = fill_agg_slots(build_aggregation_sql(graph, shape), {"agg1": "MAX"})
    assert connection.execute(text(sql)).fetchall() == [(Decimal("7.50"), 2)]
