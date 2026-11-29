"""Definition of done for ANT-43: the whole join layer from Postgres.

fetch -> graph -> annotations (checked in next to this test) -> ontology
check -> join trees -> dedup -> count report. A change anywhere in the chain
shows up as a count change. Never skipped: if the Docker Postgres is not
running the fixture fails, it does not skip (start it with
`docker compose up -d`).
"""

from collections import Counter
from pathlib import Path

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    build_annotated_graph,
    count_join_trees,
    fetch_schema_graph,
    find_all_join_variants,
)
from brutal_sql.flow.test_join_report_postgres import EXPECTED
from brutal_sql.graph import (
    Graph,
    JoinType,
    find_spanning_trees,
    generate_join_variants,
    unique_join_trees,
)
from brutal_sql.graph.annotations import annotations_from_json, draft_annotations

pytestmark = pytest.mark.postgres

ANNOTATIONS_FILE = Path(__file__).with_name("test_joins_shop_annotations.json")


def annotated_shop(settings: ConnectionSettings) -> Graph:
    """Return joins_shop with the checked-in annotations applied and validated."""
    annotations = annotations_from_json(ANNOTATIONS_FILE.read_text())
    return build_annotated_graph(settings, annotations)


def test_annotations_file_is_complete(joins_shop_schema: ConnectionSettings) -> None:
    annotations = annotations_from_json(ANNOTATIONS_FILE.read_text())
    draft = draft_annotations(fetch_schema_graph(joins_shop_schema))
    assert annotations["tables"].keys() == draft["tables"].keys()
    assert annotations["edges"].keys() == draft["edges"].keys()
    graph = annotated_shop(joins_shop_schema)
    assert all(node.table_type is not None for node in graph.nodes)


def test_count_table_without_the_self_join_is_golden(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = annotated_shop(joins_shop_schema)
    graph.remove_node("managers")
    graph.remove_node("employee")
    rows = count_join_trees(graph, 5)
    assert rows == EXPECTED
    assert sum(row.total for row in rows) == 316


def test_self_join_gives_four_trees_all_rooted_at_employee(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = annotated_shop(joins_shop_schema)
    tree = find_spanning_trees(graph, ["employee", "managers"])[0]
    trees = unique_join_trees(generate_join_variants(graph, tree))
    assert [join_tree.root for join_tree in trees] == ["employee"] * 4
    assert Counter(join_tree.edges[0].join_type for join_tree in trees) == Counter(
        [JoinType.INNER, JoinType.LEFT, JoinType.ANTI, JoinType.SEMI]
    )


def test_no_managers_rooted_outer_tree_exists(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = annotated_shop(joins_shop_schema)
    tree = find_spanning_trees(graph, ["employee", "managers"])[0]
    variants = generate_join_variants(graph, tree)
    outer_roots = [
        variant.root
        for variant in variants
        if variant.edges[0].join_type is not JoinType.INNER
    ]
    assert outer_roots == ["employee"] * 3
    for variant in find_all_join_variants(graph, 5):
        if variant.root == "managers":
            assert all(edge.join_type is JoinType.INNER for edge in variant.edges)
