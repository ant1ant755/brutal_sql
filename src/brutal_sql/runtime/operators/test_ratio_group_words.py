"""Tests for ratio_group_words (ANT-131): a share groups by the named column."""

import re

from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph, TableColumn
from brutal_sql.runtime.operators.ratio_group_words import (
    attribute_names,
    date_columns,
    ends_phrase,
    find_node,
    group_clause,
    group_phrase_names,
    is_shared,
    names_share,
    outside_clause,
    qualified_group_names,
)
from brutal_sql.runtime.operators.ratio_words import name_regex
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


def start_of(question: str, group: OutputItem) -> int | None:
    """Return where group_clause starts for question, or None."""
    clause = group_clause(GRAPH, question, group)
    return None if clause is None else clause[0]


def test_group_clause_finds_the_whole_phrase() -> None:
    clause = (BY_ORDER_DATE.index("by"), len(BY_ORDER_DATE))
    assert group_clause(GRAPH, BY_ORDER_DATE, ORDERED_AT) == clause
    assert start_of("share by order dates", ORDERED_AT) == 6
    assert start_of("share by order", ORDER_KEY) == 6
    assert start_of("share by country in UK", COUNTRY) == 6
    assert start_of("share by customer name", NAME) == 6
    assert start_of("share by country %", COUNTRY) == 6
    assert start_of("share by country (%)", COUNTRY) == 6


def test_group_clause_ends_at_punctuation_and_takes_the_last_phrase() -> None:
    assert group_clause(GRAPH, "share by country, please", COUNTRY) == (6, 16)
    question = "share by country of total amount by country"
    assert start_of(question, COUNTRY) == question.rindex("by")
    assert group_clause(GRAPH, "by country, share", COUNTRY) == (0, 10)


def test_group_clause_refuses_a_longer_phrase_or_another_column() -> None:
    assert group_clause(GRAPH, BY_ORDER_DATE, ORDER_KEY) is None
    assert start_of("share by order month", ORDER_KEY) is None
    assert start_of("share by customer country", CUSTOMER_KEY) is None
    assert start_of("share by customer's country", CUSTOMER_KEY) is None
    assert start_of("share by date", ORDERED_AT) is None
    assert start_of("share by countryside", COUNTRY) is None
    assert start_of("share of country", COUNTRY) is None


def test_group_clause_refuses_a_shared_bare_name() -> None:
    assert start_of("share by name", NAME) is None


def test_outside_clause_keeps_both_sides_apart() -> None:
    assert outside_clause("a by b, c", (2, 6)) == "a  , , c"
    assert outside_clause("by b", (0, 4)) == " , "


def test_names_share_needs_the_measure_outside_the_group_clause() -> None:
    orders = item("orders", "id")
    count = OutputItem("count_orders", "COUNT", orders.column, KEY, "number of orders")
    assert names_share(GRAPH, "share of orders by country", count, COUNTRY)
    assert names_share(GRAPH, "for each country, share of orders", count, COUNTRY)
    assert not names_share(GRAPH, "share by country of the orders", count, COUNTRY)
    assert not names_share(GRAPH, "share of orders by order date", count, ORDER_KEY)


def test_name_regex_joins_words_by_spaces_or_underscores() -> None:
    pattern = re.compile(name_regex("order date"))
    assert pattern.fullmatch("order_date") and pattern.fullmatch("order  date")
    assert not pattern.fullmatch("orderdate")
    assert re.compile(name_regex("a.b")).fullmatch("axb") is None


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
    assert ends_phrase("by order %", 8)
    assert ends_phrase("by order (%)", 8)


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
