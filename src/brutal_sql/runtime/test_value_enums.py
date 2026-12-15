"""Tests for finding the enum labels of a question (ANT-95)."""

from brutal_sql.db.table_metadata import (
    ColumnMetadata,
    ForeignKeyMetadata,
    TableMetadata,
)
from brutal_sql.flow.schema_to_graph import convert_tables_to_graph
from brutal_sql.graph import EntityAttribute, EntityNode, Graph, TableColumn
from brutal_sql.runtime import ValueKind, enum_label_columns, find_enum_values

ORDERS_STATUS = TableColumn("orders", "status")
PAYMENTS_STATUS = TableColumn("payments", "status")


def table(name: str, labels: tuple[str, ...]) -> EntityNode:
    """Return a table with an id and an enum status column."""
    return EntityNode(
        name,
        [
            EntityAttribute("id", "id"),
            EntityAttribute("status", "status", enum_values=labels),
            EntityAttribute("note", "note"),
        ],
        primary_key=("id",),
    )


def shop_graph() -> Graph:
    """Return orders and payments, both with the label "pending"."""
    return Graph(
        "shop",
        [
            table("orders", ("pending", "shipped", "partially shipped", "in-progress")),
            table("payments", ("pending", "paid", "")),
        ],
    )


def found(question: str) -> list[tuple[str, tuple[TableColumn, ...]]]:
    """Return each label found with its columns."""
    return [
        (value.value, value.columns)
        for value in find_enum_values(question, shop_graph())
    ]


def test_index_lists_each_label_with_its_columns() -> None:
    index = enum_label_columns(shop_graph())
    assert index["pending"] == (ORDERS_STATUS, PAYMENTS_STATUS)
    assert index["paid"] == (PAYMENTS_STATUS,)


def test_index_skips_empty_labels() -> None:
    assert "" not in enum_label_columns(shop_graph())


def test_a_label_matches_whole_word() -> None:
    [value] = find_enum_values("orders with status shipped", shop_graph())
    assert value.kind is ValueKind.ENUM
    assert value.value == "shipped" and value.columns == (ORDERS_STATUS,)
    assert value.words.text == "shipped" and value.words.start == 19


def test_a_label_matches_any_case_and_keeps_the_schema_spelling() -> None:
    [value] = find_enum_values("orders that are PAID", shop_graph())
    assert value.value == "paid" and value.words.text == "PAID"


def test_a_label_inside_a_word_does_not_match() -> None:
    assert found("unpaid orders, pendingX and shippedness") == []


def test_a_label_of_several_columns_returns_all_of_them() -> None:
    assert found("pending things") == [("pending", (ORDERS_STATUS, PAYMENTS_STATUS))]


def test_the_longest_overlapping_label_wins() -> None:
    assert found("orders partially shipped") == [
        ("partially shipped", (ORDERS_STATUS,))
    ]


def test_a_label_with_a_hyphen_matches() -> None:
    assert found("orders in-progress now") == [("in-progress", (ORDERS_STATUS,))]


def test_labels_are_ordered_by_position() -> None:
    assert [label for label, _ in found("paid or shipped or pending")] == [
        "paid",
        "shipped",
        "pending",
    ]


def test_mirror_columns_are_included() -> None:
    employee = TableMetadata(
        name="employee",
        columns=(
            ColumnMetadata("id", "INTEGER", nullable=False),
            ColumnMetadata("manager_id", "INTEGER"),
            ColumnMetadata("state", "employee_state", enum_values=("retired",)),
        ),
        primary_key=("id",),
        foreign_keys=(
            ForeignKeyMetadata(("manager_id",), "hr", "employee", ("id",), "boss"),
        ),
    )
    graph = convert_tables_to_graph("hr", [employee])
    [value] = find_enum_values("retired staff", graph)
    tables = [column.table for column in value.columns]
    assert tables[0] == "employee" and len(tables) == 2
    assert all(column.column == "state" for column in value.columns)


def test_a_graph_without_enums_finds_nothing() -> None:
    graph = Graph("shop", [EntityNode("orders", [EntityAttribute("id", "id")])])
    assert find_enum_values("pending orders", graph) == []
    assert enum_label_columns(graph) == {}


def test_no_label_gives_an_empty_list() -> None:
    assert found("more than 3 orders") == []
    assert found("") == []
