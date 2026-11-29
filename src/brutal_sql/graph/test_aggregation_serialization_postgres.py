"""ANT-60 on joins_shop: shapes saved next to their join tree file.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    fetch_schema_graph,
    find_all_join_variants,
    generate_aggregation_shapes,
)
from brutal_sql.graph import aggregation_shapes_from_json, aggregation_shapes_to_json
from brutal_sql.graph.join_tree_serialization import (
    join_trees_from_json,
    join_trees_to_json,
)

pytestmark = pytest.mark.postgres


def test_shapes_round_trip_with_the_tree_file(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    trees = find_all_join_variants(graph, 2)
    shapes = [
        named
        for tree in trees
        for named in generate_aggregation_shapes(graph, tree, 1, 1)
    ]
    tree_text = join_trees_to_json(trees, schema_name="joins_shop")
    shape_text = aggregation_shapes_to_json(shapes, schema_name="joins_shop")

    loaded_graph = fetch_schema_graph(joins_shop_schema)
    loaded_trees = join_trees_from_json(tree_text, loaded_graph)
    loaded = aggregation_shapes_from_json(shape_text, loaded_graph, loaded_trees)
    assert len(shapes) > 100
    assert loaded == [(named.shape_id, named.shape) for named in shapes]
    assert aggregation_shapes_to_json(loaded, schema_name="joins_shop") == shape_text
