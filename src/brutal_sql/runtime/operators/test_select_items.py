"""Tests for reading the output columns of a candidate's SELECT (ANT-96)."""

import dataclasses

from brutal_sql.graph import ColumnRole, TableColumn
from brutal_sql.runtime.operators import output_items, split_select_items
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    FULL_ORDERS,
    shop_graph,
)


def test_split_keeps_commas_inside_parentheses_and_quotes() -> None:
    select = '"t"."a,b", COALESCE("d"."c", 0) AS "c", COUNT(*) AS "n"'
    assert split_select_items(select) == [
        '"t"."a,b"',
        'COALESCE("d"."c", 0) AS "c"',
        'COUNT(*) AS "n"',
    ]


def test_plain_columns_carry_their_role_and_words() -> None:
    items = output_items(shop_graph(), FULL_ORDERS)
    assert [item.name for item in items] == list(FULL_ORDERS.output_columns)
    amount = items[-1]
    assert amount.expression == '"orders"."total_amount"'
    assert amount.role is ColumnRole.MEASURE
    assert amount.words == "total amount"
    assert not amount.is_aggregate


def test_count_and_agg_aliases_are_aggregates_of_their_inner_column() -> None:
    count = output_items(shop_graph(), COUNT_BY_CUSTOMER)[1]
    assert count.is_aggregate and count.words == "number of orders"
    assert count.expression == 'COUNT(DISTINCT "orders"."id")'
    assert count.column == TableColumn("orders", "id")
    agg = output_items(shop_graph(), AGG_BY_STATUS)[1]
    assert agg.expression == '{agg1}("orders"."total_amount")'
    assert agg.words == "total amount" and agg.role is ColumnRole.MEASURE


def test_zero_filled_and_row_counts_are_left_out() -> None:
    candidate = dataclasses.replace(
        COUNT_BY_CUSTOMER,
        sql_template=COUNT_BY_CUSTOMER.sql_template.replace(
            'COUNT(DISTINCT "orders"."id") AS "count_orders"',
            'COUNT(*) AS "count_orders_rows"',
        ),
        output_columns=("orders.customer_id", "count_orders_rows"),
    )
    assert [item.name for item in output_items(shop_graph(), candidate)] == [
        "orders.customer_id"
    ]
    zero = dataclasses.replace(
        FULL_ORDERS,
        output_columns=FULL_ORDERS.output_columns[:-1]
        + ("orders.total_amount (zero-filled)",),
    )
    assert len(output_items(shop_graph(), zero)) == 3


def test_unknown_columns_or_unpaired_selects_give_nothing() -> None:
    unknown = dataclasses.replace(
        FULL_ORDERS,
        sql_template=FULL_ORDERS.sql_template.replace("total_amount", "missing"),
        output_columns=FULL_ORDERS.output_columns[:-1] + ("orders.missing",),
    )
    assert len(output_items(shop_graph(), unknown)) == 3
    unpaired = dataclasses.replace(FULL_ORDERS, output_columns=("orders.id",))
    assert output_items(shop_graph(), unpaired) == ()
    alias_on_plain = dataclasses.replace(
        COUNT_BY_CUSTOMER, shape_id="", candidate_id="orders[]/v1/r:orders"
    )
    assert [i.name for i in output_items(shop_graph(), alias_on_plain)] == [
        "orders.customer_id"
    ]
