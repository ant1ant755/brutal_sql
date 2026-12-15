"""Convert a schema graph to and from JSON-ready dictionaries and JSON text."""

import json
from typing import Any

from brutal_sql.graph.column_roles import parse_column_role
from brutal_sql.graph.derived_source import DerivedSource
from brutal_sql.graph.entity import (
    ColumnRole,
    Edge,
    EdgeType,
    EntityAttribute,
    EntityNode,
    TableType,
)
from brutal_sql.graph.enum_labels import enum_labels_from_list
from brutal_sql.graph.errors import GraphError
from brutal_sql.graph.mirror import MirrorSource, RowFilter
from brutal_sql.graph.schema_graph import Graph

FORMAT_VERSION = 1
EDGE_TYPES = {edge_type.value: edge_type for edge_type in EdgeType}
ROW_FILTERS = {row_filter.value: row_filter for row_filter in RowFilter}
TABLE_TYPES = {table_type.value: table_type for table_type in TableType}


def graph_to_dict(graph: Graph) -> dict[str, Any]:
    """Return the graph as plain dicts and lists, ready for json.dumps."""
    return {
        "format_version": FORMAT_VERSION,
        "schema_name": graph.schema_name,
        "nodes": [_node_to_dict(node) for node in graph.nodes],
    }


def _node_to_dict(node: EntityNode) -> dict[str, Any]:
    """Return one node with its attributes and edges as plain dicts."""
    return {
        "name": node.name,
        "attributes": [_attribute_to_dict(attribute) for attribute in node.attributes],
        "edges": [_edge_to_dict(edge) for edge in node.edges],
        "mirror_of": _mirror_to_dict(node.mirror_of),
        "table_type": None if node.table_type is None else node.table_type.value,
        "primary_key": list(node.primary_key),
        "derived_from": _derived_to_dict(node.derived_from),
    }


def _attribute_to_dict(attribute: EntityAttribute) -> dict[str, Any]:
    """Return one attribute; enum_values is written only when it has labels."""
    data: dict[str, Any] = {
        "name": attribute.name,
        "readable_name": attribute.readable_name,
        "role": None if attribute.role is None else attribute.role.value,
    }
    if attribute.enum_values:
        data["enum_values"] = list(attribute.enum_values)
    return data


def _derived_to_dict(source: DerivedSource | None) -> dict[str, Any] | None:
    """Return a derived node's definition as a plain dict, or None if not derived."""
    if source is None:
        return None
    return {
        "source_table": source.source_table,
        "key_column": source.key_column,
        "count_column": source.count_column,
        "agg_columns": list(source.agg_columns),
    }


def _mirror_to_dict(source: MirrorSource | None) -> dict[str, Any] | None:
    """Return a mirror's source as a plain dict, or None for an ordinary node."""
    if source is None:
        return None
    return {
        "physical_table": source.physical_table,
        "referencing_column": source.referencing_column,
        "referenced_column": source.referenced_column,
        "column_mapping": [list(pair) for pair in source.column_mapping],
        "row_filter": source.row_filter.value,
    }


def _edge_to_dict(edge: Edge) -> dict[str, Any]:
    """Return one edge as a plain dict; extra pairs of a composite key as lists."""
    return {
        "source_field": edge.source_field,
        "target_table": edge.target_table,
        "target_table_field": edge.target_table_field,
        "verb_label": edge.verb_label,
        "edge_type": edge.edge_type.value,
        "extra_column_pairs": [list(pair) for pair in edge.extra_column_pairs],
        "edge_id": edge.edge_id,
        "nullable": edge.nullable,
        "role_name": edge.role_name,
    }


def graph_from_dict(data: dict[str, Any]) -> Graph:
    """Rebuild a graph from graph_to_dict output; raise GraphError if malformed."""
    if not isinstance(data, dict):
        raise GraphError(f"graph data must be a dict, got {type(data).__name__}")
    if data.get("format_version") != FORMAT_VERSION:
        raise GraphError(f"unsupported graph format {data.get('format_version')!r}")
    try:
        nodes = [_node_from_dict(node) for node in data["nodes"]]
        return Graph(data["schema_name"], nodes)
    except (KeyError, TypeError, AttributeError) as error:
        raise GraphError(f"malformed graph data: {error!r}") from error


def _node_from_dict(data: dict[str, Any]) -> EntityNode:
    """Rebuild one node, its attributes and its edges."""
    attributes = [
        _attribute_from_dict(data["name"], item) for item in data["attributes"]
    ]
    edges = [_edge_from_dict(edge) for edge in data["edges"]]
    mirror_of = _mirror_from_dict(data.get("mirror_of"))
    table_type = _table_type_from_value(data.get("table_type"))
    primary_key = tuple(data.get("primary_key", ()))
    derived_from = _derived_from_dict(data.get("derived_from"))
    return EntityNode(
        data["name"],
        attributes,
        edges,
        mirror_of,
        table_type,
        primary_key,
        derived_from=derived_from,
    )


def _attribute_from_dict(node_name: str, data: dict[str, Any]) -> EntityAttribute:
    """Rebuild one attribute of node_name with its role and enum labels."""
    owner = f"{node_name}.{data['name']}"
    role = _role_from_value(data.get("role"), owner)
    labels = enum_labels_from_list(data.get("enum_values"), owner)
    return EntityAttribute(data["name"], data["readable_name"], role, labels)


def _derived_from_dict(data: dict[str, Any] | None) -> DerivedSource | None:
    """Rebuild a derived node's definition; None (or a missing key) means none."""
    if data is None:
        return None
    agg_columns = data["agg_columns"]
    if not isinstance(agg_columns, list):
        raise GraphError(f"agg_columns must be a list, got {agg_columns!r}")
    return DerivedSource(
        data["source_table"],
        data["key_column"],
        data["count_column"],
        tuple(agg_columns),
    )


def _table_type_from_value(value: object) -> TableType | None:
    """Rebuild a node's table type; None (or a missing key) means not annotated."""
    if value is None:
        return None
    table_type = TABLE_TYPES.get(value) if isinstance(value, str) else None
    if table_type is None:
        raise GraphError(f"unknown table_type {value!r}")
    return table_type


def _mirror_from_dict(data: dict[str, Any] | None) -> MirrorSource | None:
    """Rebuild a mirror's source; None (or a missing key) means an ordinary node."""
    if data is None:
        return None
    row_filter = ROW_FILTERS.get(data["row_filter"])
    if row_filter is None:
        raise GraphError(f"unknown row_filter {data['row_filter']!r}")
    return MirrorSource(
        data["physical_table"],
        data["referencing_column"],
        data["referenced_column"],
        tuple(_pair_from_list(pair) for pair in data["column_mapping"]),
        row_filter,
    )


def _pair_from_list(
    pair: object, field_name: str = "column_mapping"
) -> tuple[object, ...]:
    """Return a two-column list as a tuple; raise GraphError otherwise."""
    if not isinstance(pair, list):
        raise GraphError(f"{field_name} entry must be a list, got {pair!r}")
    return tuple(pair)


def _extra_pairs_from_list(pairs: object) -> tuple[tuple[object, ...], ...]:
    """Rebuild an edge's extra column pairs; a missing key (None) means none."""
    if pairs is None:
        return ()
    if not isinstance(pairs, list):
        raise GraphError(f"extra_column_pairs must be a list, got {pairs!r}")
    return tuple(_pair_from_list(pair, "extra_column_pairs") for pair in pairs)


def _require_edge_identity(data: dict[str, Any]) -> None:
    """Raise GraphError unless the edge data has both edge_id and nullable keys."""
    for key in ("edge_id", "nullable"):
        if key not in data:
            raise GraphError(
                f"edge {data.get('source_field')!r} -> "
                f"{data.get('target_table')!r} is missing {key!r}"
            )


def _edge_from_dict(data: dict[str, Any]) -> Edge:
    """Rebuild one edge; raise GraphError for an unknown type or missing identity."""
    edge_type = EDGE_TYPES.get(data["edge_type"])
    if edge_type is None:
        raise GraphError(f"unknown edge_type {data['edge_type']!r}")
    _require_edge_identity(data)
    return Edge(
        data["source_field"],
        data["target_table"],
        data["target_table_field"],
        data["verb_label"],
        edge_type,
        _extra_pairs_from_list(data.get("extra_column_pairs")),
        edge_id=data["edge_id"],
        nullable=data["nullable"],
        role_name=data.get("role_name"),
    )


def graph_to_json(graph: Graph) -> str:
    """Return the graph as indented JSON text."""
    return json.dumps(graph_to_dict(graph), indent=2)


def graph_from_json(text: str) -> Graph:
    """Rebuild a graph from graph_to_json output; raise GraphError if invalid."""
    if not isinstance(text, str):
        raise GraphError(f"graph JSON must be a string, got {type(text).__name__}")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise GraphError(f"invalid graph JSON: {error}") from error
    return graph_from_dict(data)


def _role_from_value(value: object, column: str) -> ColumnRole | None:
    """Return the role stored for a column; None (or missing) means not set."""
    return None if value is None else parse_column_role(value, column)
