"""Tests that a ratio keeps the whole's rows and is never filtered after (ANT-102).

Review of PR #103: on 3-table trees, a part joined to a third table, or an
inner join that drops or repeats whole rows, gave a wrong percentage; and a
WHERE added after a share would make every share 1.
"""

import copy
import dataclasses

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, Graph
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import RatioOperator, WhereOperator
from brutal_sql.runtime.operators.ratio_forms import joins_part_to_whole
from brutal_sql.runtime.operators.sql_clauses import selects_a_window
from brutal_sql.runtime.operators.test_ratio import (
    COUNT,
    JOIN_CUSTOMER,
    LEFT_COMPLAINTS,
    ORDERS_FROM,
    SUM_BY_COUNTRY,
    aggregation,
    ratio_parameters,
    shop_graph,
)

PART = "percentage of orders that got a complaint"
JOIN_ITEMS = (
    'JOIN "shop"."order_items" AS "order_items" ON '
    '"order_items"."order_id" = "orders"."id"'
)


def counted_orders(*joins: str) -> Candidate:
    """Return an ungrouped count of orders with these JOIN lines."""
    lines = "\n".join(joins)
    return aggregation(
        f'SELECT {COUNT} AS "count_orders"\n{ORDERS_FROM}\n{lines}',
        ("count_orders",),
        "orders, number of orders.",
    )


def nullable_customer_graph() -> Graph:
    """Return the shop graph with orders.customer_id nullable."""
    graph = shop_graph()
    for node in graph.nodes:
        node.edges = [
            (
                dataclasses.replace(edge, nullable=True)
                if {node.name, edge.target_table} == {"orders", "customer"}
                else edge
            )
            for edge in node.edges
        ]
    return graph


def test_an_inner_to_one_join_along_a_required_key_keeps_the_whole() -> None:
    candidate = counted_orders(JOIN_CUSTOMER, LEFT_COMPLAINTS)
    ratio = RatioOperator(shop_graph()).apply(candidate, ratio_parameters(PART))
    assert ratio.output_columns == ("percentage",)


def test_an_inner_to_many_join_drops_whole_rows() -> None:
    candidate = counted_orders(JOIN_ITEMS, LEFT_COMPLAINTS)
    operator = RatioOperator(shop_graph())
    assert not operator.applies_to(candidate, ratio_parameters(PART))


def test_an_inner_join_along_a_nullable_key_drops_whole_rows() -> None:
    candidate = counted_orders(JOIN_CUSTOMER, LEFT_COMPLAINTS)
    operator = RatioOperator(nullable_customer_graph())
    assert not operator.applies_to(candidate, ratio_parameters(PART))


def test_a_part_joined_to_a_third_table_is_not_the_whole_s_part() -> None:
    by_customer = (
        'LEFT JOIN "shop"."complaints" AS "complaints" ON '
        '"complaints"."order_id" = "customer"."id"'
    )
    candidate = counted_orders(JOIN_CUSTOMER, by_customer)
    operator = RatioOperator(shop_graph())
    assert not operator.applies_to(candidate, ratio_parameters(PART))


def test_joins_part_to_whole_reads_the_outer_on_only() -> None:
    sql = f"SELECT 1\n{ORDERS_FROM}\n{LEFT_COMPLAINTS}"
    assert joins_part_to_whole(sql, "complaints", "orders")
    assert not joins_part_to_whole(sql, "complaints", "customer")
    mirror = (
        'SELECT 1\nFROM "s"."employee" AS "employee"\nLEFT JOIN (SELECT m."id" '
        'FROM "s"."employee" AS e JOIN "s"."employee" AS m ON e."x" = m."id") '
        'AS "managers" ON "managers"."id" = "employee"."manager_id"'
    )
    assert joins_part_to_whole(mirror, "managers", "employee")
    two_left = f"{sql}\n{LEFT_COMPLAINTS}"
    assert not joins_part_to_whole(two_left, "complaints", "orders")
    assert not joins_part_to_whole(f"SELECT 1\n{ORDERS_FROM}", "complaints", "orders")


def country_enum_graph() -> Graph:
    """Return the shop graph with customer.country labels UK and DE."""
    graph = copy.deepcopy(shop_graph())
    customer = next(node for node in graph.nodes if node.name == "customer")
    customer.attributes[1] = EntityAttribute(
        "country", "country", ColumnRole.CATEGORY, ("UK", "DE")
    )
    return graph


def test_where_never_filters_a_share_after_the_ratio() -> None:
    graph = country_enum_graph()
    question = "share of total amount by country in UK"
    parameters = {"value": extract_values(question, graph)[0], "question": question}
    where = WhereOperator(graph)
    assert where.applies_to(SUM_BY_COUNTRY, parameters)
    share = RatioOperator(graph).apply(SUM_BY_COUNTRY, ratio_parameters(question))
    assert not where.applies_to(share, parameters)
    with pytest.raises(OperatorError):
        where.apply(share, parameters)


def test_selects_a_window_reads_the_select_line_only() -> None:
    assert selects_a_window('SELECT SUM(SUM("t"."x")) OVER () AS "r"\nFROM t')
    assert selects_a_window('SELECT RANK() over (ORDER BY "t"."x")\nFROM t')
    assert not selects_a_window('SELECT "t"."OVER ("\nFROM t')
    assert not selects_a_window('SELECT "t"."x"\nFROM t\nWHERE x OVER (')
    assert not selects_a_window("SELECT turnover (1)\nFROM t")
    with pytest.raises(OperatorError):
        selects_a_window(None)  # type: ignore[arg-type]
