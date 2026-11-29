"""Primary keys on built graph nodes, including the mirror node (no database)."""

import json

from brutal_sql.flow.schema_to_graph import convert_tables_to_graph
from brutal_sql.flow.self_reference import build_mirror_node
from brutal_sql.flow.test_self_reference import MANAGER_KEY, SCHEMA, employee
from brutal_sql.graph import CountItem, JoinTree, count_items
from brutal_sql.graph.serialization import graph_from_json, graph_to_json


def test_mirror_node_takes_the_referenced_key() -> None:
    mirror = build_mirror_node(employee(MANAGER_KEY), MANAGER_KEY)
    assert mirror.primary_key == ("id",)


def test_mirror_node_gets_a_count_item() -> None:
    graph = convert_tables_to_graph(SCHEMA, [employee(MANAGER_KEY)])
    tree = JoinTree("managers", ("managers",), (), graph=graph)
    assert count_items(graph, tree) == [CountItem("managers", "id")]


def test_graph_json_without_primary_keys_loads_with_empty_keys() -> None:
    data = json.loads(
        graph_to_json(convert_tables_to_graph(SCHEMA, [employee(MANAGER_KEY)]))
    )
    for node in data["nodes"]:
        del node["primary_key"]
    restored = graph_from_json(json.dumps(data))
    assert all(node.primary_key == () for node in restored.nodes)
