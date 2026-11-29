"""Definition of done for ANT-58 on joins_shop: the estimate is never low.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    estimate_candidates,
    fetch_schema_graph,
    find_all_join_variants,
    generate_aggregation_shapes,
    shape_bound,
)

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize(("max_groupby", "max_aggs"), [(1, 1), (1, 2), (2, 2)])
def test_every_tree_bound_is_at_least_its_real_count(
    joins_shop_schema: ConnectionSettings, max_groupby: int, max_aggs: int
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    trees = find_all_join_variants(graph, 3)
    assert trees
    for tree in trees:
        real = len(generate_aggregation_shapes(graph, tree, max_groupby, max_aggs))
        assert shape_bound(graph, tree, max_groupby, max_aggs) >= real


def test_rows_count_the_join_trees_of_each_size(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    rows = estimate_candidates(graph, 3, 1, 1)
    trees = find_all_join_variants(graph, 3)
    assert [row.tables for row in rows] == [1, 2, 3]
    assert sum(row.join_trees for row in rows) == len(trees)
