"""Save and load aggregation shapes as versioned JSON, next to the join trees.

Format (version 1)::

    {
      "format_version": 1,
      "schema_name": "joins_shop",
      "shapes": [
        {
          "shape_id": "customer+orders[...]/g1",
          "tree_key": {"tables": ["customer", "orders"],
                       "edges": [["orders_customer_id_fkey", "inner", ""]]},
          "group_columns": [["customer", "country"]],
          "agg_slots": [{"slot_id": "agg1", "table": "orders",
                         "column": "total_amount"}],
          "count_items": [{"table": "orders", "key_column": "id"}]
        }
      ]
    }

A shape names its join tree by canonical key, so loading needs the join
trees (from the M1.27 tree file) as well as the graph. Each loaded shape is
rebuilt as an AggregationShape (roles, output tables, repeats) and checked
again for fan-out: no AGG slot on a repeated table. The same shapes always
give the same text.
"""

import json
from collections.abc import Iterable, Sequence
from typing import Any

from brutal_sql.graph.aggregation_shape import (
    AggregationShape,
    AggregationShapeError,
    AggSlot,
    CountItem,
)
from brutal_sql.graph.fan_out import repeated_tables
from brutal_sql.graph.join_key import CanonicalKey, canonical_key
from brutal_sql.graph.join_tree import JoinTree
from brutal_sql.graph.schema_graph import Graph

AGGREGATION_FORMAT_VERSION = 1
SHAPE_KEYS = ("shape_id", "tree_key", "group_columns", "agg_slots", "count_items")
IdentifiedShape = tuple[str, AggregationShape]


def aggregation_shapes_to_json(
    shapes: Iterable[IdentifiedShape], *, schema_name: str
) -> str:
    """Return (shape_id, shape) pairs of one schema as indented JSON text."""
    entries = [_shape_to_dict(*_identified(item)) for item in shapes]
    data = {
        "format_version": AGGREGATION_FORMAT_VERSION,
        "schema_name": schema_name,
        "shapes": entries,
    }
    return json.dumps(data, indent=2)


def _identified(item: object) -> IdentifiedShape:
    """Return item as a (shape_id, shape) pair, else raise."""
    if not isinstance(item, tuple) or len(item) != 2:
        raise AggregationShapeError(f"expected a (shape_id, shape) pair, got {item!r}")
    shape_id, shape = item
    if not isinstance(shape, AggregationShape):
        raise AggregationShapeError(f"not an AggregationShape: {shape!r}")
    return _text(shape_id, "shape_id"), shape


def _shape_to_dict(shape_id: str, shape: AggregationShape) -> dict[str, Any]:
    """Return one shape as plain dicts and lists."""
    key = canonical_key(shape.tree)
    return {
        "shape_id": shape_id,
        "tree_key": {
            "tables": list(key.tables),
            "edges": [list(edge) for edge in key.edges],
        },
        "group_columns": [list(column) for column in shape.group_columns],
        "agg_slots": [
            {"slot_id": slot.slot_id, "table": slot.table, "column": slot.column}
            for slot in shape.agg_slots
        ],
        "count_items": [
            {"table": item.table, "key_column": item.key_column}
            for item in shape.count_items
        ],
    }


def aggregation_shapes_from_json(
    text: str, graph: Graph, trees: Sequence[JoinTree]
) -> list[IdentifiedShape]:
    """Rebuild (shape_id, shape) pairs, each on its tree from trees.

    Raises AggregationShapeError for invalid JSON, an unknown format version,
    another schema, a malformed entry, a tree key that is not in trees, a
    shape that breaks the AggregationShape rules, or an AGG slot on a
    repeated table.
    """
    data = _parse(text)
    if data.get("schema_name") != graph.schema_name:
        raise AggregationShapeError(
            f"aggregation shapes are for schema {data.get('schema_name')!r}, "
            f"not {graph.schema_name!r}"
        )
    entries = data.get("shapes")
    if not isinstance(entries, list):
        raise AggregationShapeError("aggregation shape JSON needs a 'shapes' list")
    by_key = {canonical_key(tree): tree for tree in trees}
    shapes = [_shape_from_dict(entry, graph, by_key) for entry in entries]
    ids = [shape_id for shape_id, _ in shapes]
    if len(set(ids)) != len(ids):
        raise AggregationShapeError("aggregation shape JSON repeats a shape_id")
    return shapes


def _parse(text: str) -> dict[str, Any]:
    """Parse the JSON text and check its format version."""
    if not isinstance(text, str):
        raise AggregationShapeError(f"shape JSON must be a string, got {type(text)}")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise AggregationShapeError(
            f"invalid aggregation shape JSON: {error}"
        ) from error
    if not isinstance(data, dict):
        raise AggregationShapeError("aggregation shape JSON must be an object")
    version = data.get("format_version")
    if type(version) is not int or version != AGGREGATION_FORMAT_VERSION:
        raise AggregationShapeError(
            f"unsupported aggregation shape format {version!r}; "
            f"expected {AGGREGATION_FORMAT_VERSION}"
        )
    return data


def _shape_from_dict(
    entry: object, graph: Graph, by_key: dict[CanonicalKey, JoinTree]
) -> IdentifiedShape:
    """Rebuild one shape on its tree and check it again."""
    if not isinstance(entry, dict) or set(entry) != set(SHAPE_KEYS):
        raise AggregationShapeError(f"malformed aggregation shape entry: {entry!r}")
    shape_id = _text(entry["shape_id"], "shape_id")
    tree = by_key.get(_key_from_dict(entry["tree_key"]))
    if tree is None:
        raise AggregationShapeError(
            f"shape {shape_id!r} names a join tree that is not in the tree file"
        )
    groups = tuple(_pair(column) for column in _list(entry["group_columns"]))
    slots = tuple(_slot(slot) for slot in _list(entry["agg_slots"]))
    counts = tuple(_count(item) for item in _list(entry["count_items"]))
    shape = AggregationShape(tree, groups, slots, counts, graph=graph)
    _require_no_fan_out(graph, shape_id, shape)
    return shape_id, shape


def _key_from_dict(value: object) -> CanonicalKey:
    """Return the CanonicalKey a 'tree_key' entry describes."""
    if not isinstance(value, dict) or set(value) != {"tables", "edges"}:
        raise AggregationShapeError(f"malformed tree_key: {value!r}")
    tables = tuple(_text(table, "tree_key table") for table in _list(value["tables"]))
    edges = []
    for edge in _list(value["edges"]):
        if not isinstance(edge, list) or len(edge) != 3:
            raise AggregationShapeError(f"malformed tree_key edge: {edge!r}")
        edge_id, join_type = _text(edge[0], "edge_id"), _text(edge[1], "join_type")
        if not isinstance(edge[2], str):
            raise AggregationShapeError(f"malformed tree_key edge: {edge!r}")
        edges.append((edge_id, join_type, edge[2]))
    return CanonicalKey(tables, tuple(edges))


def _require_no_fan_out(
    graph: Graph, shape_id: object, shape: AggregationShape
) -> None:
    """Raise AggregationShapeError if an AGG slot sits on a repeated table."""
    repeated = set(repeated_tables(graph, shape.tree))
    for slot in shape.agg_slots:
        if slot.table in repeated:
            raise AggregationShapeError(
                f"shape {shape_id!r}: agg slot {slot.table}.{slot.column} is on a "
                f"table whose rows the joins repeat"
            )


def _list(value: object) -> list[Any]:
    """Return value if it is a list, else raise AggregationShapeError."""
    if not isinstance(value, list):
        raise AggregationShapeError(f"expected a list, got {value!r}")
    return value


def _pair(value: object) -> tuple[str, str]:
    """Return a [table, column] entry as a pair."""
    if not isinstance(value, list) or len(value) != 2:
        raise AggregationShapeError(f"expected [table, column], got {value!r}")
    return _text(value[0], "group table"), _text(value[1], "group column")


def _slot(value: object) -> AggSlot:
    """Rebuild one AggSlot; AggSlot checks its fields."""
    fields = _fields(value, ("slot_id", "table", "column"))
    return AggSlot(
        fields["slot_id"],
        _text(fields["table"], "agg slot table"),
        _text(fields["column"], "agg slot column"),
    )


def _count(value: object) -> CountItem:
    """Rebuild one CountItem; AggregationShape checks it against the graph."""
    fields = _fields(value, ("table", "key_column"))
    key_column = fields["key_column"]
    if key_column is not None:
        key_column = _text(key_column, "count key_column")
    return CountItem(_text(fields["table"], "count table"), key_column)


def _fields(value: object, keys: tuple[str, ...]) -> dict[str, Any]:
    """Return a dict entry that has exactly the given keys, else raise."""
    if not isinstance(value, dict) or set(value) != set(keys):
        raise AggregationShapeError(f"expected keys {list(keys)}, got {value!r}")
    return value


def _text(value: object, what: str) -> str:
    """Return value if it is a non-blank string, else raise."""
    if not isinstance(value, str) or not value.strip():
        raise AggregationShapeError(f"{what} must be a non-blank string, got {value!r}")
    return value
