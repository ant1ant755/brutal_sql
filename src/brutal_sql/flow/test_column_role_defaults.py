"""Tests for default column roles of tables read from the database."""

import pytest

from brutal_sql.db.table_metadata import (
    ColumnMetadata,
    ForeignKeyMetadata,
    TableMetadata,
)
from brutal_sql.flow.column_role_defaults import column_role, key_column_names
from brutal_sql.graph import ColumnRole, GraphError

ORDERS = TableMetadata(
    "orders",
    (
        ColumnMetadata("id", "INTEGER"),
        ColumnMetadata("customer_id", "INTEGER"),
        ColumnMetadata("total", "NUMERIC(10, 2)"),
        ColumnMetadata("status", "TEXT"),
    ),
    primary_key=("id",),
    foreign_keys=(
        ForeignKeyMetadata(
            ("customer_id",), "shop", "customer", ("id",), name="orders_customer_fk"
        ),
    ),
)


def test_key_columns_are_the_primary_and_foreign_keys() -> None:
    assert key_column_names(ORDERS) == {"id", "customer_id"}


def test_roles_of_each_column() -> None:
    roles = {column.name: column_role(ORDERS, column) for column in ORDERS.columns}
    assert roles == {
        "id": ColumnRole.KEY,
        "customer_id": ColumnRole.KEY,
        "total": ColumnRole.MEASURE,
        "status": ColumnRole.CATEGORY,
    }


def test_a_table_with_no_keys_has_no_key_columns() -> None:
    table = TableMetadata("log", (ColumnMetadata("line", "TEXT"),))
    assert key_column_names(table) == set()
    assert column_role(table, table.columns[0]) is ColumnRole.CATEGORY


def test_a_column_with_a_blank_type_is_rejected() -> None:
    column = ColumnMetadata("x", "INTEGER")
    object.__setattr__(column, "data_type", " ")
    with pytest.raises(GraphError, match="data_type"):
        column_role(ORDERS, column)
