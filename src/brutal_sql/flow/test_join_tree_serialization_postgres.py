"""Round-trip of every join tree of joins_shop through JSON (ANT-41).

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.graph import (
    generate_anti_variants,
    generate_left_variants,
    join_trees_from_json,
    join_trees_to_json,
)

pytestmark = pytest.mark.postgres


def test_every_tree_and_variant_of_joins_shop_round_trips(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    trees = []
    for tree in find_all_join_trees(graph, 5):
        trees.append(tree)
        trees += generate_left_variants(
            graph, tree, nested_left=True, bracketed_left=True
        )
        trees += generate_anti_variants(graph, tree)
    text = join_trees_to_json(trees, schema_name=graph.schema_name)
    assert join_trees_from_json(text, graph) == trees
    assert join_trees_to_json(trees, schema_name=graph.schema_name) == text
