"""Tests for ratio_group_words (ANT-131): a share groups by the named column."""

from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph, TableColumn
from brutal_sql.runtime.operators.ratio_group_words import (
    attribute_names,
    date_columns,
    ends_phrase,
    find_node,
    group_phrase_names,
    group_phrase_start,
    is_shared,
    qualified_group_names,
)
from brutal_sql.runtime.operators.select_items import OutputItem

KEY, DATE, TEXT = ColumnRole.KEY, ColumnRole.DATE, ColumnRole.TEXT
TABLES = {
    "orders": {"id": KEY, "customer_id": KEY, "ordered_at": DATE},
    "customer": {"id": KEY, "name": TEXT, "country": ColumnRole.CATEGORY},
    "employee": {"id": KEY, "name": TEXT},
    "deliveries": {"id": KEY, "sent_at": DATE, "received_at": DATE},
}


def make_graph() -> Graph:
    """Return orders, customer, employee (a second "name") and deliveries
    (two date columns)."""
    nodes = [
        EntityNode(
            table,
            [EntityAttribute(name, name, role) for name, role in columns.items()],
            primary_key=("id",),
        )
        for table, columns in TABLES.items()
    ]
    graph = Graph("shop", nodes)
    graph.add_foreign_key("orders", "customer_id", "customer", "id", "a", "b")
    return graph


GRAPH = make_graph()


def item(table: str, column: str) -> OutputItem:
    """Return the GROUP BY output item of table.column."""
    role = TABLES[table][column]
    expression = f'"{table}"."{column}"'
    words = column.replace("_", " ")
    return OutputItem(expression, expression, TableColumn(table, column), role, words)


ORDERED_AT, ORDER_KEY = item("orders", "ordered_at"), item("orders", "id")
NAME, CUSTOMER_KEY = item("customer", "name"), item("customer", "id")
COUNTRY, SENT_AT = item("customer", "country"), item("deliveries", "sent_at")
BY_ORDER_DATE = "share of quantity by order date"


def test_group_phrase_start_finds_the_whole_phrase() -> None:
    start = BY_ORDER_DATE.index("by")
    assert group_phrase_start(GRAPH, BY_ORDER_DATE, ORDERED_AT) == start
    assert group_phrase_start(GRAPH, "share by order dates", ORDERED_AT) == 6
    assert group_phrase_start(GRAPH, "share by order", ORDER_KEY) == 6
    assert group_phrase_start(GRAPH, "share by country in UK", COUNTRY) == 6
    assert group_phrase_start(GRAPH, "share by country, please", COUNTRY) == 6
    assert group_phrase_start(GRAPH, "share by customer name", NAME) == 6


def test_group_phrase_start_takes_the_last_phrase() -> None:
    question = "share by country of total amount by country"
    assert group_phrase_start(GRAPH, question, COUNTRY) == question.rindex("by")


def test_group_phrase_start_refuses_a_longer_phrase_or_another_column() -> None:
    assert group_phrase_start(GRAPH, BY_ORDER_DATE, ORDER_KEY) is None
    assert group_phrase_start(GRAPH, "share by order month", ORDER_KEY) is None
    assert group_phrase_start(GRAPH, "share by customer country", CUSTOMER_KEY) is None
    assert group_phrase_start(GRAPH, "share by customer's country", CUSTOMER_KEY) is (
        None
    )
    assert group_phrase_start(GRAPH, "share by date", ORDERED_AT) is None
    assert group_phrase_start(GRAPH, "share by countryside", COUNTRY) is None
    assert group_phrase_start(GRAPH, "share of country", COUNTRY) is None


def test_group_phrase_start_refuses_a_shared_bare_name() -> None:
    assert group_phrase_start(GRAPH, "share by name", NAME) is None


def test_group_phrase_names_adds_qualified_names_and_drops_shared_ones() -> None:
    names = group_phrase_names(GRAPH, NAME)
    assert "customer name" in names and "name" not in names
    assert "country" in group_phrase_names(GRAPH, COUNTRY)
    assert "order" in group_phrase_names(GRAPH, ORDER_KEY)
    assert "order date" not in group_phrase_names(GRAPH, ORDER_KEY)


def test_qualified_group_names_name_the_only_date_of_a_table() -> None:
    names = qualified_group_names(GRAPH, ORDERED_AT)
    assert {"order date", "orders date", "order ordered at"} <= set(names)
    assert "customer country" in qualified_group_names(GRAPH, COUNTRY)


def test_qualified_group_names_refuse_keys_two_dates_and_unknown_tables() -> None:
    assert qualified_group_names(GRAPH, ORDER_KEY) == ()
    assert "delivery date" not in qualified_group_names(GRAPH, SENT_AT)
    unknown = OutputItem("x", "x", TableColumn("nowhere", "x"), TEXT, "x")
    assert qualified_group_names(GRAPH, unknown) == ()


def test_ends_phrase_at_the_end_punctuation_or_a_connective_word() -> None:
    assert ends_phrase("by order", 8)
    assert ends_phrase("by order, now", 8)
    assert ends_phrase("by order? yes", 8)
    assert ends_phrase("by order in 2026", 8)
    assert ends_phrase("by order of the customer", 8)


def test_ends_phrase_refuses_another_word_or_a_possessive() -> None:
    assert not ends_phrase("by order date", 8)
    assert not ends_phrase("by order month", 8)
    assert not ends_phrase("by customer's country", 11)
    assert not ends_phrase("by order_date", 8)
    assert not ends_phrase("by order-date", 8)
    assert not ends_phrase("by customer\u2019s country", 11)


def test_is_shared_only_for_a_bare_name_two_columns_use() -> None:
    assert is_shared(GRAPH, "name", NAME)
    assert not is_shared(GRAPH, "country", COUNTRY)
    assert not is_shared(GRAPH, "customer", CUSTOMER_KEY)
    assert not is_shared(GRAPH, "customer name", NAME)


def test_attribute_names_are_lower_case_readable_names() -> None:
    assert attribute_names("ordered_at", "Order Time") == {"ordered at", "order time"}
    assert "ordered_at" not in attribute_names("ordered_at", "ordered_at")


def test_find_node_and_date_columns() -> None:
    orders = find_node(GRAPH, "orders")
    assert orders is not None and date_columns(orders) == 1
    deliveries = find_node(GRAPH, "deliveries")
    assert deliveries is not None and date_columns(deliveries) == 2
    customer = find_node(GRAPH, "customer")
    assert customer is not None and date_columns(customer) == 0
    assert find_node(GRAPH, "nowhere") is None
