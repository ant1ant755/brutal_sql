"""Tests for the compare-group helpers: column pairs and table rows (ANT-101)."""

import copy

from brutal_sql.graph import ColumnRole, TableColumn, build_derived_node
from brutal_sql.runtime.hints import MatchedWords
from brutal_sql.runtime.operators import choose_column_pair
from brutal_sql.runtime.operators.compare_group_rules import rows_match_table
from brutal_sql.runtime.operators.group_columns import (
    comparable_roles,
    physical_column,
    table_names,
)
from brutal_sql.runtime.operators.select_items import OutputItem, output_items
from brutal_sql.runtime.operators.test_compare_group_columns import (
    SALARIES,
    staff_graph,
)
from brutal_sql.runtime.operators.test_compare_overall_negative import LEFT_ORDERS
from brutal_sql.runtime.operators.test_where import orders_candidate, shop_graph

GREATER = MatchedWords("greater than", 21, 33)
QUESTION = "employee with salary greater than managers salary"


def item(table: str, column: str, role: ColumnRole | None) -> OutputItem:
    """Return a plain output item of table.column with the given role."""
    expression = f'"{table}"."{column}"'
    return OutputItem(
        f"{table}.{column}", expression, TableColumn(table, column), role, column
    )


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
    shop = copy.deepcopy(shop_graph())
    shop.add_foreign_key("orders", "customer_id", "customer", "id", "a", "b")
    derived = build_derived_node(
        shop, "orders", "customer_id", max_aggs=2, agg_columns=("total_amount",)
    )
    shop.add_node(derived)
    assert physical_column(shop, item(derived.name, "agg1", ColumnRole.MEASURE)) is None


def test_table_names_give_singular_and_plural() -> None:
    assert table_names("managers") == ("manager", "managers")
    assert table_names("employee") == ("employee", "employees")
    assert table_names("order_items") == ("order item", "order items")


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


def test_rows_match_table_on_a_lone_table_but_not_left_joined() -> None:
    orders = orders_candidate("id", "total_amount")
    assert rows_match_table(shop_graph(), orders, "orders") is True
    assert rows_match_table(shop_graph(), LEFT_ORDERS, "orders") is False
