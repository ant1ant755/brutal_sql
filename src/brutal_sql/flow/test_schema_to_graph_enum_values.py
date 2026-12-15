"""Tests that enum labels go from column metadata to graph attributes (M5.03)."""

from brutal_sql.db.table_metadata import (
    ColumnMetadata,
    ForeignKeyMetadata,
    TableMetadata,
)
from brutal_sql.flow.schema_to_graph import build_entity_node, convert_tables_to_graph

LABELS = ("active", "on_leave", "retired")


def make_employee_table() -> TableMetadata:
    """Return a self-referencing employee table with an enum state column."""
    return TableMetadata(
        name="employee",
        columns=(
            ColumnMetadata("id", "INTEGER", nullable=False),
            ColumnMetadata("manager_id", "INTEGER"),
            ColumnMetadata("state", "employee_state", enum_values=LABELS),
            ColumnMetadata("name", "TEXT"),
        ),
        primary_key=("id",),
        foreign_keys=(
            ForeignKeyMetadata(("manager_id",), "hr", "employee", ("id",), "boss"),
        ),
    )


def labels_by_column(node: object) -> dict[str, tuple[str, ...]]:
    """Return each attribute's enum labels by attribute name."""
    return {a.name: a.enum_values for a in node.attributes}  # type: ignore


def test_entity_node_attributes_carry_enum_labels() -> None:
    labels = labels_by_column(build_entity_node(make_employee_table()))
    assert labels == {"id": (), "manager_id": (), "state": LABELS, "name": ()}


def test_mirror_node_keeps_the_labels_of_its_columns() -> None:
    graph = convert_tables_to_graph("hr", [make_employee_table()])
    mirrors = [node for node in graph.nodes if node.mirror_of is not None]
    assert mirrors, "expected a mirror node for the self reference"
    labels = labels_by_column(mirrors[0])
    assert labels["state"] == LABELS
    assert labels["name"] == ()
