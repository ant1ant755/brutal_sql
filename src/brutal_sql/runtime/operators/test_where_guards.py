"""ANT-126: WHERE refuses HAVING over a whole table, grouped COUNTs whose
group the question does not name, and a bare-word year on an unnamed column.

The graph is a three-table tree: customer -> orders -> order_items ->
products, so a COUNT of order items can be grouped per order, per product
or, across three tables, per customer.
"""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime import extract_values
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.runtime.operators.select_items import output_items
from brutal_sql.runtime.operators.test_where import (
    AGG_BY_STATUS,
    COUNT_BY_CUSTOMER,
    CUSTOMER_ATTRIBUTES,
    FULL_ORDERS,
    ORDERS_NODE,
)
from brutal_sql.runtime.operators.where_guards import (
    group_name,
    is_count_aggregate,
    may_filter,
    names_a_group,
)

COUNT_ITEMS = 'COUNT(DISTINCT "order_items"."id") AS "count_order_items"'
ITEMS_FROM = 'FROM "shop"."order_items" AS "order_items"'


def tree_graph() -> Graph:
    """Return customer, orders, order_items and products, roles set."""
    items = [
        EntityAttribute("id", "id", ColumnRole.KEY),
        EntityAttribute("order_id", "order_id", ColumnRole.KEY),
        EntityAttribute("product_id", "product_id", ColumnRole.KEY),
        EntityAttribute("quantity", "quantity", ColumnRole.MEASURE),
    ]
    products = [
        EntityAttribute("id", "id", ColumnRole.KEY),
        EntityAttribute("title", "title", ColumnRole.CATEGORY),
    ]
    return Graph(
        "shop",
        [
            ORDERS_NODE,
            EntityNode("customer", CUSTOMER_ATTRIBUTES, primary_key=("id",)),
            EntityNode("order_items", items, primary_key=("id",)),
            EntityNode("products", products, primary_key=("id",)),
        ],
    )


def aggregation(
    name: str, sql: str, columns: tuple[str, ...], slots: tuple[str, ...] = ()
) -> Candidate:
    """Return an aggregation candidate (it has a shape) with sql."""
    return Candidate(
        candidate_id=f"{name}/g4/r:x",
        sentence=f"{name}.",
        sql_template=sql,
        slots=slots,
        tree_key=f"{name}[]",
        shape_id=f"{name}[]/g4",
        output_columns=columns,
    )


def items_per(key: str) -> Candidate:
    """Return order items counted per order_items.<key>."""
    return aggregation(
        f"items_by_{key}",
        f'SELECT "order_items"."{key}", {COUNT_ITEMS}\n{ITEMS_FROM}\n'
        f'GROUP BY "order_items"."{key}"',
        (f"order_items.{key}", "count_order_items"),
    )


ITEMS_BY_ORDER = items_per("order_id")
ITEMS_BY_PRODUCT = items_per("product_id")
ITEMS_BY_CUSTOMER = aggregation(
    "items_by_customer",
    f'SELECT "customer"."id", {COUNT_ITEMS}\n'
    'FROM "shop"."customer" AS "customer"\n'
    'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = "customer"."id"\n'
    'JOIN "shop"."order_items" AS "order_items" ON "order_items"."order_id" = '
    '"orders"."id"\nGROUP BY "customer"."id"',
    ("customer.id", "count_order_items"),
)
ALL_ORDERS_COUNT = aggregation(
    "all_orders",
    'SELECT COUNT(DISTINCT "orders"."id") AS "count_orders"\n'
    'FROM "shop"."orders" AS "orders"',
    ("count_orders",),
)
ALL_ORDERS_SUM = aggregation(
    "all_sum",
    'SELECT {agg1}("orders"."total_amount") AS "agg1"\n'
    'FROM "shop"."orders" AS "orders"',
    ("agg1",),
    ("agg1",),
)
ORDERS_PER_DAY = aggregation(
    "orders_by_day",
    'SELECT "orders"."ordered_at", COUNT(DISTINCT "orders"."id") AS "count_orders"'
    '\nFROM "shop"."orders" AS "orders"\nGROUP BY "orders"."ordered_at"',
    ("orders.ordered_at", "count_orders"),
)


def applies(candidate: Candidate, question: str) -> bool:
    """Return True if WHERE filters candidate by the question's first value."""
    graph = tree_graph()
    value = extract_values(question, graph)[0]
    parameters = {"value": value, "question": question}
    return WhereOperator(graph).applies_to(candidate, parameters)


def chosen_guard(candidate: Candidate, question: str | None, text: str) -> bool:
    """Return may_filter for the candidate's first aggregate or measure."""
    graph = tree_graph()
    items = output_items(graph, candidate)
    item = next(item for item in items if item.role is ColumnRole.MEASURE)
    value = extract_values(text, graph)[0]
    return may_filter(candidate, item, items, value, question)


@pytest.mark.parametrize(
    "question", ["7 orders", "more than 7 orders", "show 2 orders", "orders 3"]
)
def test_a_count_over_the_whole_table_is_never_filtered(question: str) -> None:
    assert not applies(ALL_ORDERS_COUNT, question)


def test_an_aggregate_over_the_whole_table_is_never_filtered() -> None:
    assert not applies(ALL_ORDERS_SUM, "total amount more than 50")
    assert not chosen_guard(ALL_ORDERS_SUM, None, "more than 50")


def test_a_grouped_aggregate_is_still_filtered() -> None:
    assert applies(AGG_BY_STATUS, "statuses with total amount more than 50")
    assert applies(COUNT_BY_CUSTOMER, "customers with more than 2 orders")


@pytest.mark.parametrize("question", ["show 7 orders", "more than 1 orders"])
def test_a_grouped_count_whose_group_is_not_named_is_not_filtered(
    question: str,
) -> None:
    assert not applies(ORDERS_PER_DAY, question)
    assert not applies(COUNT_BY_CUSTOMER, question)


def test_naming_the_group_column_filters_the_grouped_count() -> None:
    assert applies(ORDERS_PER_DAY, "ordered at with more than 1 orders")


def test_without_the_question_a_grouped_count_may_be_filtered() -> None:
    assert chosen_guard(ORDERS_PER_DAY, None, "show 7 orders")


def test_order_items_tie_is_resolved_only_by_the_named_group() -> None:
    assert applies(ITEMS_BY_ORDER, "orders with more than 1 order items")
    assert not applies(ITEMS_BY_PRODUCT, "orders with more than 1 order items")
    assert applies(ITEMS_BY_PRODUCT, "products with more than 1 order items")
    assert not applies(ITEMS_BY_ORDER, "products with more than 1 order items")


def test_the_counted_noun_never_names_a_group() -> None:
    """The "order" of "order items" is not the group "order"."""
    for candidate in (ITEMS_BY_ORDER, ITEMS_BY_PRODUCT, ITEMS_BY_CUSTOMER):
        assert not applies(candidate, "more than 1 order items")


def test_a_three_table_count_needs_its_group_named() -> None:
    assert applies(ITEMS_BY_CUSTOMER, "customers with more than 1 order items")
    assert not applies(ITEMS_BY_CUSTOMER, "products with more than 1 order items")


@pytest.mark.parametrize(
    "question", ["orders over 2024", "orders above 1999", "orders under 2050"]
)
def test_a_bare_word_year_on_an_unnamed_column_is_refused(question: str) -> None:
    assert not applies(FULL_ORDERS, question)


@pytest.mark.parametrize(
    "question",
    [
        "orders with total amount over 2024",
        "orders over 100",
        "orders over 2100",
        "orders more than 2024",
    ],
)
def test_a_named_column_or_a_number_that_is_no_year_is_filtered(
    question: str,
) -> None:
    assert applies(FULL_ORDERS, question)


def test_group_name_of_keys_ids_and_other_columns() -> None:
    items = {
        item.name: item
        for item in output_items(tree_graph(), ITEMS_BY_CUSTOMER)
        + output_items(tree_graph(), ORDERS_PER_DAY)
        + output_items(tree_graph(), ITEMS_BY_ORDER)
    }
    assert group_name(items["customer.id"]) == "customer"
    assert group_name(items["orders.ordered_at"]) == "ordered at"
    assert group_name(items["order_items.order_id"]) == "order"


def test_is_count_aggregate() -> None:
    graph = tree_graph()
    count = output_items(graph, ITEMS_BY_ORDER)[1]
    assert is_count_aggregate(count)
    assert not is_count_aggregate(output_items(graph, ITEMS_BY_ORDER)[0])
    assert not is_count_aggregate(output_items(graph, AGG_BY_STATUS)[1])


def test_names_a_group() -> None:
    items = output_items(tree_graph(), ITEMS_BY_PRODUCT)
    count = items[1]
    assert names_a_group("products with more than 1 order items", count, items)
    assert names_a_group("each product with 2 order items", count, items)
    assert not names_a_group("more than 1 order items", count, items)
    assert not names_a_group("orders with 2 order items", count, items)
    assert not names_a_group("", count, items)


def test_group_name_of_a_plain_column_is_never_its_table() -> None:
    items = output_items(tree_graph(), AGG_BY_STATUS)
    status = next(item for item in items if not item.is_aggregate)
    assert group_name(status) == "status"
    assert group_name(status) != "orders"
