"""Save and load join trees as versioned JSON.

Format (version 1)::

    {
      "format_version": 1,
      "schema_name": "joins_shop",
      "trees": [
        {
          "root": "customer",
          "tables": ["customer", "orders"],
          "edges": [
            {"edge_id": "orders_customer_id_fkey", "parent_table": "customer",
             "child_table": "orders", "join_type": "left", "wrapped": false}
          ]
        }
      ]
    }

A JoinTree does not hold its schema name, so writing takes it as an argument.
Loading checks the schema name against the graph and rebuilds every tree with
the graph, so the JoinTree rules (connected, no loop, known edge_id, ...)
apply. The same trees always give the same text.
"""

import json
from typing import Any

from brutal_sql.graph.join_tree import JoinTree, JoinTreeError, JoinType, TreeEdge
from brutal_sql.graph.schema_graph import Graph

JOIN_TREE_FORMAT_VERSION = 1
JOIN_TYPES = {join_type.value: join_type for join_type in JoinType}
EDGE_KEYS = ("edge_id", "parent_table", "child_table", "join_type", "wrapped")


def join_trees_to_json(trees: list[JoinTree], *, schema_name: str) -> str:
    """Return the trees of one schema as indented JSON text."""
    for tree in trees:
        if not isinstance(tree, JoinTree):
            raise JoinTreeError(f"not a JoinTree: {tree!r}")
    data = {
        "format_version": JOIN_TREE_FORMAT_VERSION,
        "schema_name": schema_name,
        "trees": [_tree_to_dict(tree) for tree in trees],
    }
    return json.dumps(data, indent=2)


def _tree_to_dict(tree: JoinTree) -> dict[str, Any]:
    """Return one tree as plain dicts and lists."""
    return {
        "root": tree.root,
        "tables": list(tree.tables),
        "edges": [
            {
                "edge_id": edge.edge_id,
                "parent_table": edge.parent_table,
                "child_table": edge.child_table,
                "join_type": edge.join_type.value,
                "wrapped": edge.wrapped,
            }
            for edge in tree.edges
        ],
    }


def join_trees_from_json(text: str, graph: Graph) -> list[JoinTree]:
    """Rebuild the trees from join_trees_to_json output, checked against graph.

    Raises JoinTreeError for invalid JSON, an unknown format version, another
    schema, a malformed entry, or a tree that breaks the JoinTree rules (e.g.
    an edge_id that is not in the graph).
    """
    data = _parse(text)
    if data.get("schema_name") != graph.schema_name:
        raise JoinTreeError(
            f"join trees are for schema {data.get('schema_name')!r}, "
            f"not {graph.schema_name!r}"
        )
    trees = data.get("trees")
    if not isinstance(trees, list):
        raise JoinTreeError("join tree JSON needs a 'trees' list")
    return [_tree_from_dict(entry, graph) for entry in trees]


def _parse(text: str) -> dict[str, Any]:
    """Parse the JSON text and check its format version."""
    if not isinstance(text, str):
        raise JoinTreeError(f"join tree JSON must be a string, got {type(text)}")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise JoinTreeError(f"invalid join tree JSON: {error}") from error
    if not isinstance(data, dict):
        raise JoinTreeError("join tree JSON must be an object")
    if data.get("format_version") != JOIN_TREE_FORMAT_VERSION:
        raise JoinTreeError(
            f"unsupported join tree format {data.get('format_version')!r}; "
            f"expected {JOIN_TREE_FORMAT_VERSION}"
        )
    return data


def _tree_from_dict(entry: object, graph: Graph) -> JoinTree:
    """Rebuild one tree; JoinTree checks it against the graph."""
    if not isinstance(entry, dict) or not {"root", "tables", "edges"} <= set(entry):
        raise JoinTreeError(f"malformed join tree entry: {entry!r}")
    if not isinstance(entry["tables"], list) or not isinstance(entry["edges"], list):
        raise JoinTreeError(f"tables and edges must be lists: {entry!r}")
    edges = tuple(_edge_from_dict(edge) for edge in entry["edges"])
    return JoinTree(entry["root"], tuple(entry["tables"]), edges, graph=graph)


def _edge_from_dict(entry: object) -> TreeEdge:
    """Rebuild one tree edge; TreeEdge checks its fields."""
    if not isinstance(entry, dict) or not set(EDGE_KEYS) <= set(entry):
        raise JoinTreeError(f"malformed join tree edge: {entry!r}")
    join_type = JOIN_TYPES.get(entry["join_type"])
    if join_type is None:
        raise JoinTreeError(f"unknown join_type {entry['join_type']!r}")
    return TreeEdge(
        entry["edge_id"],
        entry["parent_table"],
        entry["child_table"],
        join_type,
        entry["wrapped"],
    )
