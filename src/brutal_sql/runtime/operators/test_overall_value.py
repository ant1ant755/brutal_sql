"""Tests for the overall value and its allowlists (ANT-100)."""

import copy
from types import MappingProxyType

import pytest

from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    MirrorSource,
    TableColumn,
    build_derived_node,
)
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    allowed_pair,
    comparable_node,
    extreme_hint,
    overall_subquery,
)
from brutal_sql.runtime.operators.select_items import OutputItem
from brutal_sql.runtime.operators.test_where import shop_graph

MEASURE = ColumnRole.MEASURE


def item(table: str, column: str) -> OutputItem:
    """Return a plain measure output item of table.column."""
    expression = f'"{table}"."{column}"'
    return OutputItem(
        f"{table}.{column}", expression, TableColumn(table, column), MEASURE, column
    )


def staff_graph() -> Graph:
    """Return employee (with a salary) and its mirror managers."""
    columns = [EntityAttribute("id", "id", ColumnRole.KEY)]
    salary = EntityAttribute("salary", "salary", MEASURE)
    employee = EntityNode("employee", [*columns, salary, EntityAttribute("m", "m")])
    source = MirrorSource("employee", "m", "id", (("id", "id"), ("salary", "salary")))
    managers = EntityNode("managers", [*columns, salary], mirror_of=source)
    return Graph("staff", [employee, managers])


@pytest.mark.parametrize(
    ("comparison", "function", "expected"),
    [
        (">", "AVG", (">", "AVG")),
        ("<", None, ("<", "AVG")),
        ("=", "MAX", ("=", "MAX")),
        (None, "MIN", ("=", "MIN")),
    ],
)
def test_allowed_pairs(comparison: object, function: object, expected: tuple) -> None:
    assert allowed_pair(comparison, function) == expected


@pytest.mark.parametrize(
    ("comparison", "function"),
    [
        (">", "MAX"),
        ("<", "MIN"),
        ("<", "MAX"),
        (">", "SUM"),
        (">", "COUNT"),
        ("=", "AVG"),
        (">=", "AVG"),
        (None, "AVG"),
        ("> 0; DROP TABLE x", "AVG"),
        (">", "avg"),
        ([">"], "AVG"),
        (">", 1),
    ],
)
def test_other_pairs_are_not_allowed(comparison: object, function: object) -> None:
    assert allowed_pair(comparison, function) is None


def test_comparable_node_is_the_column_table() -> None:
    graph = shop_graph()
    assert comparable_node(graph, item("orders", "total_amount")).name == "orders"
    assert comparable_node(graph, item("missing", "total_amount")) is None


def test_mirror_node_has_no_table_of_its_own() -> None:
    graph = staff_graph()
    assert comparable_node(graph, item("employee", "salary")) is not None
    assert comparable_node(graph, item("managers", "salary")) is None


def test_derived_node_has_no_table_of_its_own() -> None:
    graph = copy.deepcopy(shop_graph())
    graph.add_foreign_key("orders", "customer_id", "customer", "id", "a", "b")
    derived = build_derived_node(
        graph, "orders", "customer_id", max_aggs=2, agg_columns=("total_amount",)
    )
    graph.add_node(derived)
    assert comparable_node(graph, item(derived.name, "agg1")) is None


def test_overall_subquery_reads_the_table_only_under_its_own_alias() -> None:
    graph = shop_graph()
    node = graph.get_node("orders")
    assert overall_subquery(graph, node, "total_amount", "AVG") == (
        '(SELECT AVG("overall"."total_amount") FROM "shop"."orders" AS "overall")'
    )


def test_overall_subquery_quotes_identifiers() -> None:
    graph = staff_graph()
    node = graph.get_node("employee")
    subquery = overall_subquery(graph, node, 'odd"name', "MAX")
    assert '"overall"."odd""name"' in subquery


@pytest.mark.parametrize("function", ["SUM", "avg", "AVG) FROM x; --", None])
def test_overall_subquery_refuses_other_functions(function: object) -> None:
    graph = shop_graph()
    with pytest.raises(OperatorError, match="function must be one of"):
        overall_subquery(graph, graph.get_node("orders"), "total_amount", function)


@pytest.mark.parametrize(
    ("question", "function"),
    [("orders with the highest total amount", "MAX"), ("the lowest amount", "MIN")],
)
def test_extreme_hint_from_a_one_winner_ordering(question: str, function: str) -> None:
    order = next(h for h in read_hints(question) if h.operator == "order_limit")
    hint = extreme_hint(order)
    assert hint.operator == "compare_overall"
    assert dict(hint.parameters) == {"comparison": "=", "function": function}
    assert hint.words == order.words


def order_hint(**parameters: object) -> Hint:
    """Return an order_limit hint with the given parameters."""
    words = (MatchedWords("the highest", 0, 11),)
    return Hint("order_limit", MappingProxyType(parameters), words, "test")


@pytest.mark.parametrize(
    "hint",
    [
        order_hint(direction="DESC", n=3),
        order_hint(direction="DESC", n=True),
        order_hint(direction="UP", n=1),
        order_hint(n=1),
        Hint("agg_fill", MappingProxyType({"function": "MAX"}), (), "test"),
        "the highest",
        None,
    ],
)
def test_extreme_hint_refuses_other_hints(hint: object) -> None:
    assert extreme_hint(hint) is None
