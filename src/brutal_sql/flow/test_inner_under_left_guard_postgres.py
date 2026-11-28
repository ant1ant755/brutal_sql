"""Definition of done for ANT-27 on joins_shop: every variant passes the guard.

Never skipped: start the database with `docker compose up -d`.
"""

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import fetch_schema_graph, find_all_join_trees
from brutal_sql.graph import JoinTree, generate_left_variants

pytestmark = pytest.mark.postgres


def test_every_variant_from_m1_09_to_m1_12_passes_the_rule(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    checked = 0
    for tree in find_all_join_trees(graph, 5):
        for nested in (False, True):
            for bracketed in (False, True):
                for variant in generate_left_variants(
                    graph, tree, nested_left=nested, bracketed_left=bracketed
                ):
                    rebuilt = JoinTree(
                        variant.root, variant.tables, variant.edges, graph=graph
                    )
                    assert rebuilt == variant
                    checked += 1
    assert checked > 0
