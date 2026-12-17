"""Tests for compare_group's form 2 column pairs (ANT-101)."""

import copy

from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    TableColumn,
    build_derived_node,
)
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators import choose_column_pair
from brutal_sql.runtime.operators.group_columns import (
    comparable_roles,
    has_aggregate_words,
    names_a_column,
    physical_column,
    table_names,
)
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.test_compare_group_columns import (
    SALARIES,
    staff_graph,
)
from brutal_sql.runtime.operators.test_where import ORDERS_NODE, shop_graph

GREATER = MatchedWords("greater than", 21, 33)
QUESTION = "employee with salary greater than managers salary"
PRICES = ("order_items.unit_price", "products.unit_price")


def item(table: str, column: str, role: ColumnRole | None) -> OutputItem:
    """Return a plain output item of table.column with the given role."""
    expression = f'"{table}"."{column}"'
    return OutputItem(
        f"{table}.{column}", expression, TableColumn(table, column), role, column
    )


def products_graph() -> Graph:
    """Return orders, order_items and products; the last two have a unit_price."""
    price = EntityAttribute("unit_price", "unit_price", ColumnRole.MEASURE)
    key = EntityAttribute("id", "id", ColumnRole.KEY)
    products = EntityNode("products", [key, price], primary_key=("id",))
    items = EntityNode("order_items", [key, price], primary_key=("id",))
    return Graph("shop", [ORDERS_NODE, items, products])


def price_items() -> tuple[OutputItem, ...]:
    """Return order_items.unit_price, products.unit_price, orders.total_amount."""
    return (
        item("order_items", "unit_price", ColumnRole.MEASURE),
        item("products", "unit_price", ColumnRole.MEASURE),
        item("orders", "total_amount", ColumnRole.MEASURE),
    )


def comparison_words(question: str) -> MatchedWords:
    """Return the span of "greater than" in question."""
    start = question.index("greater than")
    return MatchedWords("greater than", start, start + len("greater than"))


def derived_shop() -> tuple[Graph, OutputItem]:
    """Return the shop graph with orders_by_customer, and its agg1 column."""
    shop = copy.deepcopy(shop_graph())
    shop.add_foreign_key("orders", "customer_id", "customer", "id", "a", "b")
    derived = build_derived_node(
        shop, "orders", "customer_id", max_aggs=2, agg_columns=("total_amount",)
    )
    shop.add_node(derived)
    return shop, item(derived.name, "agg1", ColumnRole.MEASURE)


def test_a_mirror_column_reads_its_physical_column() -> None:
    graph = staff_graph()
    managers = item("managers", "salary", ColumnRole.MEASURE)
    employee = item("employee", "salary", ColumnRole.MEASURE)
    assert physical_column(graph, managers) == TableColumn("employee", "salary")
    assert physical_column(graph, employee) == TableColumn("employee", "salary")


def test_unknown_and_derived_columns_have_no_physical_column() -> None:
    graph = staff_graph()
    assert physical_column(graph, item("planet", "salary", None)) is None
    assert physical_column(graph, item("managers", "manager_id", None)) is None
    shop, summary = derived_shop()
    assert physical_column(shop, summary) is None


def test_table_names_give_singular_and_plural() -> None:
    assert table_names("managers") == ("manager", "managers")
    assert table_names("employee") == ("employee", "employees")
    assert table_names("order_items") == ("order item", "order items")


def test_table_names_keep_words_ending_in_s() -> None:
    assert "statu" not in table_names("status")
    assert "addres" not in table_names("address")


def test_comparable_roles_are_the_same_measure_or_date() -> None:
    salary = item("employee", "salary", ColumnRole.MEASURE)
    hired = item("employee", "hired_at", ColumnRole.DATE)
    assert comparable_roles(salary, salary) and comparable_roles(hired, hired)
    assert not comparable_roles(salary, hired)
    name = item("employee", "name", ColumnRole.CATEGORY)
    key = item("employee", "id", ColumnRole.KEY)
    assert not comparable_roles(name, name) and not comparable_roles(key, key)


def test_choose_column_pair_names_both_sides() -> None:
    items = output_items(staff_graph(), SALARIES)
    pair = choose_column_pair(staff_graph(), items, GREATER, QUESTION)
    assert pair is not None and pair.right_table == "managers"
    assert (pair.left.name, pair.right.name) == ("employee.salary", "managers.salary")


def test_choose_column_pair_refuses_bad_questions() -> None:
    items = output_items(staff_graph(), SALARIES)
    assert choose_column_pair(staff_graph(), items, GREATER, None) is None
    assert choose_column_pair(staff_graph(), items, GREATER, 5) is None
    assert choose_column_pair(staff_graph(), (), GREATER, QUESTION) is None


def test_two_tables_the_question_names_are_compared() -> None:
    question = "order items with unit price greater than products unit price"
    words = comparison_words(question)
    pair = choose_column_pair(products_graph(), price_items(), words, question)
    assert pair is not None and pair.right_table == "products"
    assert (pair.left.name, pair.right.name) == PRICES


def test_two_tables_need_the_left_table_named() -> None:
    question = "with unit price greater than products unit price"
    words = comparison_words(question)
    assert choose_column_pair(products_graph(), price_items(), words, question) is None


def test_columns_of_different_names_are_not_compared() -> None:
    question = "orders with total amount greater than products unit price"
    words = comparison_words(question)
    assert choose_column_pair(products_graph(), price_items(), words, question) is None


def test_an_aggregate_word_before_the_right_column_is_not_a_row_value() -> None:
    for word in ("average", "total", "sum of the", "highest"):
        question = (
            f"order items with unit price greater than the {word} products unit price"
        )
        words = comparison_words(question)
        found = choose_column_pair(products_graph(), price_items(), words, question)
        assert found is None, word


def test_has_aggregate_words() -> None:
    assert has_aggregate_words(" the average ") and has_aggregate_words("SUM of")
    assert not has_aggregate_words(" products ") and not has_aggregate_words("")
    assert not has_aggregate_words(" totally ")


def test_a_derived_summary_column_is_never_a_side() -> None:
    shop, summary = derived_shop()
    total = item("orders", "total_amount", ColumnRole.MEASURE)
    name = summary.column.table.replace("_", " ")
    for question in (
        f"{name} with agg1 greater than orders total amount",
        f"orders with total amount greater than {name} agg1",
    ):
        words = comparison_words(question)
        assert choose_column_pair(shop, (summary, total), words, question) is None


def test_names_a_column_by_either_name() -> None:
    assert names_a_column(staff_graph(), "employees with a salary")
    assert names_a_column(staff_graph(), "hired at before 2020")
    assert not names_a_column(
        staff_graph(), "employees earning more than their manager"
    )
    assert not names_a_column(staff_graph(), "")
