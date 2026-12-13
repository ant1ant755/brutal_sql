"""Definition of done for ANT-86 on joins_shop: pattern 6, aggregate of an aggregate.

"Average number of orders per customer, by country": count per customer in
orders_by_customer, then AVG per customer.country. Uses the ANT-82 graph
(joins_shop's e-commerce tables plus their derived nodes for max_aggs=1).

Seed step: each country of joins_shop has one customer, so AVG would equal
SUM and the zero-fill would not show. The fixture adds Dave (UK, no orders)
and Erin (DE, 1 order) and gives Carol a second order, inside one
connection's transaction, and rolls them back. Never skipped: start the
database with `docker compose up -d`.
"""

from decimal import Decimal
from typing import Iterator

import pytest
from sqlalchemy import Connection

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    check_candidate_limit,
    generate_aggregation_shapes,
    generate_schema_aggregation_shapes,
    shape_bound,
)
from brutal_sql.flow.aggregation_shapes import NamedShape
from brutal_sql.flow.size_estimate import estimate_trees
from brutal_sql.flow.test_derived_join_trees_postgres import extended_shop
from brutal_sql.graph import (
    AggregationShape,
    Graph,
    JoinTree,
    JoinType,
    TableColumn,
    derived_nodes_in,
)
from brutal_sql.sql import build_aggregation_sql, fill_agg_slots
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree
from brutal_sql.sql.test_derived_join_sql_postgres import run_sql
from brutal_sql.sql.test_join_builder_postgres import open_connection

pytestmark = pytest.mark.postgres

COUNTRY = TableColumn("customer", "country")
COUNT = TableColumn("orders_by_customer", "count_orders")
FILLED = 'COALESCE("orders_by_customer"."count_orders", 0)'
RAW = '"orders_by_customer"."count_orders"'

SEED_ROWS = [
    "INSERT INTO joins_shop.customer VALUES (4, 'Dave', 'UK'), (5, 'Erin', 'DE')",
    """INSERT INTO joins_shop.orders VALUES
        (13, 3, '2026-04-01', 2.00), (14, 5, '2026-04-02', 9.00)""",
]

HAND_WRITTEN_INNER = """
SELECT customer.country, AVG(z.order_count)
FROM joins_shop.customer AS customer
JOIN (SELECT customer_id, COUNT(id) AS order_count
      FROM joins_shop.orders GROUP BY customer_id) AS z
  ON z.customer_id = customer.id
GROUP BY customer.country
"""

HAND_WRITTEN_LEFT = """
SELECT customer.country, AVG(COALESCE(z.order_count, 0))
FROM joins_shop.customer AS customer
LEFT JOIN (SELECT customer_id, COUNT(id) AS order_count
           FROM joins_shop.orders GROUP BY customer_id) AS z
  ON z.customer_id = customer.id
GROUP BY customer.country
"""

INNER_AVERAGES = {"UK": 2.0, "DE": 1.5}
LEFT_AVERAGES = {"UK": 1.0, "FR": 0.0, "DE": 1.5}


@pytest.fixture
def seeded_connection(joins_shop_schema: ConnectionSettings) -> Iterator[Connection]:
    """A joins_shop connection with the seed rows added; rolled back afterwards.

    Per customer: Alice (UK) 2 orders, Dave (UK) 0, Bob (FR) 0, Carol (DE) 2,
    Erin (DE) 1.
    """
    with open_connection(joins_shop_schema) as connection:
        for statement in SEED_ROWS:
            connection.exec_driver_sql(statement)
        yield connection
        connection.rollback()


def pattern_6_shape(graph: Graph, tree: JoinTree) -> NamedShape:
    """The generated shape: GROUP BY customer.country, agg1 on count_orders."""
    matches = [
        named
        for named in generate_aggregation_shapes(graph, tree, 1, 1)
        if named.shape.group_columns == (COUNTRY,)
        and [(s.table, s.column) for s in named.shape.agg_slots] == [COUNT]
        and not named.shape.count_items
    ]
    assert len(matches) == 1
    return matches[0]


def averages(
    connection: Connection, settings: ConnectionSettings, sql: str
) -> dict[str, float | None]:
    """Run sql (country, average) and map country to the average as a float."""
    rows = run_sql(connection, settings, "pattern 6", sql)
    return {row[0]: None if row[1] is None else float(Decimal(row[1])) for row in rows}


def avg_sql(graph: Graph, join_type: JoinType) -> str:
    """The generated pattern 6 SQL for customer <join_type> orders_by_customer."""
    tree = customer_summary_tree(graph, join_type)
    template = build_aggregation_sql(graph, pattern_6_shape(graph, tree).shape)
    return fill_agg_slots(template, {"agg1": "AVG"})


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT])
def test_country_average_of_count_orders_is_generated(
    joins_shop_schema: ConnectionSettings, join_type: JoinType
) -> None:
    graph = extended_shop(joins_shop_schema)
    named = pattern_6_shape(graph, customer_summary_tree(graph, join_type))
    assert named.shape.agg_slots[0].slot_id == "agg1"
    assert named.shape.tree.tables == ("customer", "orders_by_customer")


def test_inner_avg_equals_the_hand_written_two_level_query(
    joins_shop_schema: ConnectionSettings, seeded_connection: Connection
) -> None:
    sql = avg_sql(extended_shop(joins_shop_schema), JoinType.INNER)
    generated = averages(seeded_connection, joins_shop_schema, sql)
    expected = averages(seeded_connection, joins_shop_schema, HAND_WRITTEN_INNER)
    assert generated == expected == INNER_AVERAGES


def test_left_avg_counts_customers_with_no_orders_as_zero(
    joins_shop_schema: ConnectionSettings, seeded_connection: Connection
) -> None:
    sql = avg_sql(extended_shop(joins_shop_schema), JoinType.LEFT)
    assert f"AVG({FILLED})" in sql
    generated = averages(seeded_connection, joins_shop_schema, sql)
    expected = averages(seeded_connection, joins_shop_schema, HAND_WRITTEN_LEFT)
    assert generated == expected == LEFT_AVERAGES


def test_without_zero_fill_left_would_skip_customers_with_no_orders(
    joins_shop_schema: ConnectionSettings, seeded_connection: Connection
) -> None:
    sql = avg_sql(extended_shop(joins_shop_schema), JoinType.LEFT)
    raw = averages(seeded_connection, joins_shop_schema, sql.replace(FILLED, RAW))
    assert raw == {**INNER_AVERAGES, "FR": None}
    assert raw != LEFT_AVERAGES


@pytest.mark.parametrize("join_type", [JoinType.INNER, JoinType.LEFT])
def test_shape_bound_covers_the_pattern_6_shapes(
    joins_shop_schema: ConnectionSettings, join_type: JoinType
) -> None:
    graph = extended_shop(joins_shop_schema)
    tree = customer_summary_tree(graph, join_type)
    real = generate_aggregation_shapes(graph, tree, 1, 1)
    assert pattern_6_shape(graph, tree) in real
    assert shape_bound(graph, tree, 1, 1) >= len(real)


def test_schema_estimate_covers_every_shape_over_derived_nodes(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = extended_shop(joins_shop_schema)
    trees = check_candidate_limit(graph, 3, 1, 1)
    shapes = generate_schema_aggregation_shapes(graph, 3, 1, 1)
    estimate = sum(row.total for row in estimate_trees(graph, trees, 1, 1))
    assert estimate >= len(trees) + len(shapes)
    assert any(slot_on_derived_node(graph, named.shape) for named in shapes)


def slot_on_derived_node(graph: Graph, shape: AggregationShape) -> bool:
    """True when an AGG slot of shape sits on a derived node's column."""
    return any(graph.get_node(slot.table).is_derived for slot in shape.agg_slots)


def count_only_derived_shapes(graph: Graph) -> list[AggregationShape]:
    """Shapes (3 tables, caps 1/1) of trees whose derived nodes are COUNT-only."""
    return [
        named.shape
        for named in generate_schema_aggregation_shapes(graph, 3, 1, 1)
        if (nodes := derived_nodes_in(graph, named.shape.tree.tables))
        and not any(node.derived_from.agg_slots for node in nodes)
    ]


def test_every_shape_over_count_summaries_runs_with_avg(
    joins_shop_schema: ConnectionSettings, seeded_connection: Connection
) -> None:
    graph = extended_shop(joins_shop_schema)
    shapes = count_only_derived_shapes(graph)
    assert any(slot_on_derived_node(graph, shape) for shape in shapes)
    for shape in shapes:
        template = build_aggregation_sql(graph, shape)
        slots = {slot.slot_id: "AVG" for slot in shape.agg_slots}
        run_sql(
            seeded_connection,
            joins_shop_schema,
            "shape",
            fill_agg_slots(template, slots),
        )
