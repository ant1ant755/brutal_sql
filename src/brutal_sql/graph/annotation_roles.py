"""Column role overrides in an annotations file.

A table entry may hold a "roles" dict of column name -> role, e.g.
"orders": {"type": "entity", "roles": {"status": "category"}}. The roles
override the defaults set when the graph was built (see column_roles). A
mirror node (e.g. managers) is its own table here: an override on employee
does not change managers, so give it its own entry if needed.
"""

import dataclasses
from typing import Any

from brutal_sql.graph.annotations import AnnotationError
from brutal_sql.graph.column_roles import parse_column_role
from brutal_sql.graph.entity import ColumnRole, EntityNode
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.schema_graph import Graph

ROLES_KEY = "roles"


def parse_role_overrides(
    graph: Graph, tables: dict[str, Any]
) -> dict[str, dict[str, ColumnRole]]:
    """Return table -> column -> role for every "roles" entry in the file.

    Raises AnnotationError naming table.column for an unknown column or an
    invalid role, or a "roles" entry that is not a dict.
    """
    overrides = {}
    for table_name, entry in tables.items():
        if not isinstance(entry, dict) or ROLES_KEY not in entry:
            continue
        overrides[table_name] = _parse_table_roles(graph, table_name, entry[ROLES_KEY])
    return overrides


def _parse_table_roles(
    graph: Graph, table_name: str, roles: object
) -> dict[str, ColumnRole]:
    """Return column -> role for one table's "roles" dict."""
    if not isinstance(roles, dict):
        raise AnnotationError(f"table {table_name!r} roles must be a dict")
    columns = {attribute.name for attribute in graph.get_node(table_name).attributes}
    parsed = {}
    for column, value in roles.items():
        name = f"{table_name}.{column}"
        if column not in columns:
            raise AnnotationError(f"unknown column {name!r} in annotations roles")
        try:
            parsed[column] = parse_column_role(value, name)
        except GraphError as error:
            raise AnnotationError(str(error)) from error
    return parsed


def with_roles(node: EntityNode, roles: dict[str, ColumnRole]) -> EntityNode:
    """Return node with the given column roles applied; other columns unchanged."""
    if not roles:
        return node
    attributes = [
        dataclasses.replace(attribute, role=roles.get(attribute.name, attribute.role))
        for attribute in node.attributes
    ]
    return dataclasses.replace(node, attributes=attributes)
