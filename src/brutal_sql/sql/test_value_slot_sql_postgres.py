"""Definition of done for ANT-87 on joins_shop: pattern 7, filter on a summary.

"Customers with more than N orders" is customer SEMI orders_by_customer with
a value slot on count_orders. joins_shop's seed rows: Alice (1) has 2 orders,
Carol (3) has 1, Bob (2) has none. Uses the ANT-82 graph (the e-commerce
tables plus their derived nodes for max_aggs=1). Never skipped: start the
database with `docker compose up -d`.
"""

import time
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, event

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import find_all_join_variants
from brutal_sql.flow.test_derived_join_trees_postgres import extended_shop
from brutal_sql.graph import (
    Graph,
    JoinType,
    TableColumn,
    ValueSlotVariant,
    canonical_key,
    generate_value_slot_variants,
)
from brutal_sql.sql import (
    FilledQuery,
    build_derived_select,
    build_value_slot_sql,
    fill_agg_slots,
    fill_value_slots,
)
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN
from brutal_sql.sql.test_derived_join_sql import customer_summary_tree
from brutal_sql.sql.test_derived_join_sql_postgres import unquoted
from brutal_sql.sql.test_join_builder_postgres import shop_connection  # noqa: F401

pytestmark = pytest.mark.postgres

COUNT_COLUMN = TableColumn("orders_by_customer", "count_orders")

TICKET_EXAMPLE = """
FROM joins_shop.customer AS customer
WHERE EXISTS (
  SELECT 1 FROM ({subquery}) AS orders_by_customer
  WHERE orders_by_customer.customer_id = customer.id
    AND orders_by_customer.count_orders {{op1}} {{value1}}
)
"""

DESIGN_DOC_QUERY = """
SELECT customer.* FROM joins_shop.customer AS customer
WHERE customer.id IN (
  SELECT customer_id FROM joins_shop.orders
  GROUP BY customer_id HAVING COUNT(id) > 1
)
ORDER BY customer.id
"""


def compact(sql: str) -> str:
    """Return sql unquoted, whitespace collapsed, no space inside brackets."""
    return unquoted(sql).replace("( ", "(").replace(" )", ")")


def count_variant(graph: Graph) -> ValueSlotVariant:
    """Return the generated variant customer SEMI orders_by_customer, count slot."""
    target = canonical_key(customer_summary_tree(graph, JoinType.SEMI))
    trees = find_all_join_variants(graph, 2)
    return next(
        variant
        for variant in generate_value_slot_variants(graph, trees)
        if canonical_key(variant.tree) == target
        and variant.value_slots[0].column == COUNT_COLUMN
    )


def run_filled(connection: Connection, query: FilledQuery) -> list[tuple]:
    """Run a filled query with its bound parameters, rows sorted by customer id."""
    rows = connection.exec_driver_sql(query.sql, query.parameters).fetchall()
    return sorted(tuple(row) for row in rows)


def customers_with(
    connection: Connection, graph: Graph, operator: str, value: int
) -> list[tuple]:
    """Return the customers whose order count compares to value by operator."""
    template = build_value_slot_sql(graph, count_variant(graph))
    query = fill_value_slots(template, {"op1": operator, "value1": value})
    return run_filled(connection, query)


@pytest.fixture
def executed_statements(
    shop_connection: Connection,  # noqa: F811
) -> Iterator[list[tuple[str, object]]]:
    """Record (statement, parameters) of every statement the connection runs."""
    recorded: list[tuple[str, object]] = []

    def record(
        conn: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        recorded.append((statement, parameters))

    event.listen(shop_connection, "before_cursor_execute", record)
    yield recorded
    event.remove(shop_connection, "before_cursor_execute", record)


def test_the_ticket_query_is_generated(joins_shop_schema: ConnectionSettings) -> None:
    graph = extended_shop(joins_shop_schema)
    template = build_value_slot_sql(graph, count_variant(graph))
    source = graph.get_node("orders_by_customer").derived_from
    subquery = build_derived_select(joins_shop_schema.schema_name, source)
    expected = TICKET_EXAMPLE.format(subquery=unquoted(subquery))
    assert compact("\n".join(template.sql.split("\n")[1:])) == compact(expected)


def test_more_than_one_order_returns_the_seeded_customer_with_two_orders(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    rows = customers_with(shop_connection, graph, ">", 1)
    assert rows == [(1, "Alice", "UK")]
    hand_written = shop_connection.exec_driver_sql(DESIGN_DOC_QUERY).fetchall()
    assert rows == [tuple(row) for row in hand_written]


def test_other_operators_and_values_filter_the_summary(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    cases = ((">=", 1), ("=", 1), ("<>", 2), (">", 2))
    ids = {
        case: [row[0] for row in customers_with(shop_connection, graph, *case)]
        for case in cases
    }
    assert ids == {(">=", 1): [1, 3], ("=", 1): [3], ("<>", 2): [3], (">", 2): []}


def test_exists_leaves_out_customers_with_no_orders(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    assert customers_with(shop_connection, graph, "<", 2) == [(3, "Carol", "DE")]
    assert customers_with(shop_connection, graph, "=", 0) == []


def test_the_value_is_sent_as_a_bound_parameter(
    joins_shop_schema: ConnectionSettings,
    shop_connection: Connection,  # noqa: F811
    executed_statements: list[tuple[str, object]],
) -> None:
    graph = extended_shop(joins_shop_schema)
    assert customers_with(shop_connection, graph, ">", 1) == [(1, "Alice", "UK")]
    statement, parameters = executed_statements[-1]
    assert '"count_orders" > %(value1)s)' in statement
    assert "> 1" not in statement
    assert parameters == {"value1": 1}


def test_every_value_slot_variant_up_to_three_tables_runs(
    joins_shop_schema: ConnectionSettings, shop_connection: Connection  # noqa: F811
) -> None:
    graph = extended_shop(joins_shop_schema)
    started = time.monotonic()
    trees = find_all_join_variants(graph, 3)
    variants = generate_value_slot_variants(graph, trees)
    for variant in variants:
        template = build_value_slot_sql(graph, variant)
        slots = set(SLOT_PATTERN.findall(template.sql))
        query = fill_value_slots(template, {"op1": ">", "value1": 0})
        sql = fill_agg_slots(query.sql, {slot: "SUM" for slot in slots})
        shop_connection.exec_driver_sql(sql + "\nLIMIT 1", query.parameters).fetchall()
    print(
        f"{len(variants)} value-slot variants ran in {time.monotonic() - started:.1f}s"
    )
    assert len(variants) > 0
    assert {variant.value_slots[0].column.column for variant in variants} == {
        "count_orders",
        "count_complaints",
        "count_order_items",
        "agg1",
    }
