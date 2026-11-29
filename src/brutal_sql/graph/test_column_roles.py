"""Tests for default column roles and role parsing."""

import pytest

from brutal_sql.graph import ColumnRole, EntityAttribute, GraphError
from brutal_sql.graph.column_roles import default_column_role, parse_column_role


@pytest.mark.parametrize(
    ("data_type", "role"),
    [
        ("INTEGER", ColumnRole.MEASURE),
        ("NUMERIC(10, 2)", ColumnRole.MEASURE),
        ("double precision", ColumnRole.MEASURE),
        ("DATE", ColumnRole.DATE),
        ("TIMESTAMP WITH TIME ZONE", ColumnRole.DATE),
        ("TIMESTAMP WITHOUT TIME ZONE", ColumnRole.DATE),
        ("TEXT", ColumnRole.CATEGORY),
        ("VARCHAR(50)", ColumnRole.CATEGORY),
        ("BOOLEAN", ColumnRole.CATEGORY),
        ("order_status", ColumnRole.CATEGORY),
        ("TIMESTAMP(3) WITH TIME ZONE", ColumnRole.DATE),
        ("JSONB", ColumnRole.CATEGORY),
        ("BYTEA", ColumnRole.CATEGORY),
        ("INTEGER[]", ColumnRole.CATEGORY),
        ("NUMERIC(10, 2)[]", ColumnRole.CATEGORY),
        ("VARCHAR(20)[]", ColumnRole.CATEGORY),
        ("date_kind", ColumnRole.CATEGORY),
        ("DATERANGE", ColumnRole.CATEGORY),
        ("TIMESTAMP[]", ColumnRole.CATEGORY),
    ],
)
def test_default_role_from_the_sql_type(data_type: str, role: ColumnRole) -> None:
    assert default_column_role(data_type, is_key=False) is role


@pytest.mark.parametrize("data_type", ["INTEGER", "TEXT", "UUID", "DATE"])
def test_key_columns_are_keys_whatever_their_type(data_type: str) -> None:
    assert default_column_role(data_type, is_key=True) is ColumnRole.KEY


@pytest.mark.parametrize(
    "data_type", ["TEXT", "VARCHAR(200)", "JSON", "JSONB", "BYTEA", "XML", "TEXT[]"]
)
def test_text_is_never_a_default(data_type: str) -> None:
    assert default_column_role(data_type, is_key=False) is not ColumnRole.TEXT


@pytest.mark.parametrize("data_type", ["", "  ", None])
def test_a_blank_data_type_is_rejected(data_type: object) -> None:
    with pytest.raises(GraphError, match="data_type"):
        default_column_role(data_type, is_key=False)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [role.value for role in ColumnRole])
def test_every_role_name_parses(value: str) -> None:
    assert parse_column_role(value, "t.c").value == value


@pytest.mark.parametrize("value", ["metric", "", None, 3, "KEY"])
def test_an_unknown_role_names_the_column(value: object) -> None:
    with pytest.raises(GraphError, match="column 'orders.status' has invalid role"):
        parse_column_role(value, "orders.status")


def test_attribute_role_defaults_to_none() -> None:
    assert EntityAttribute("id", "id").role is None
    assert EntityAttribute("id", "id", ColumnRole.KEY).role is ColumnRole.KEY


def test_attribute_role_must_be_a_column_role() -> None:
    with pytest.raises(GraphError, match="role must be a ColumnRole"):
        EntityAttribute("id", "id", "key")  # type: ignore[arg-type]
