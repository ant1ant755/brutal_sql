"""Definition of done 3 for ANT-69: aggregation sentences on the annotated joins_shop.

Every M2.07 shape of every join tree (all tables, the employee self-join and
its managers mirror included, caps as in ANT-61) gets a sentence, and shapes
of one tree get different sentences. Never skipped: start the database with
`docker compose up -d`.
"""

from collections import defaultdict

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import NamedShape
from brutal_sql.flow.test_every_aggregation_runs_postgres import every_shape
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph, TableColumn
from brutal_sql.sentences import AGGREGATE_WORD, aggregation_sentence
from brutal_sql.sentences.aggregation import column_names

pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def shapes(graph: Graph) -> list[NamedShape]:
    return every_shape(graph)


def tree_key(named: NamedShape) -> str:
    """The shape id up to its "/g<n>" suffix: the tree the shape belongs to."""
    return named.shape_id.rsplit("/g", 1)[0]


def test_every_shape_gets_a_sentence(graph: Graph, shapes: list[NamedShape]) -> None:
    assert len(shapes) > 100
    for named in shapes:
        sentence = aggregation_sentence(graph, named.shape)
        assert sentence.endswith(".") and ", " in sentence, named.shape_id


def test_shapes_of_one_tree_get_different_sentences(
    graph: Graph, shapes: list[NamedShape]
) -> None:
    by_tree: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for named in shapes:
        sentence = aggregation_sentence(graph, named.shape)
        by_tree[tree_key(named)][sentence].append(named.shape_id)
    repeats = [ids for sentences in by_tree.values() for ids in sentences.values()]
    assert [ids for ids in repeats if len(ids) > 1] == []
    assert len(by_tree) > 10


def test_slot_count_and_group_phrases_appear_in_order(
    graph: Graph, shapes: list[NamedShape]
) -> None:
    for named in shapes:
        sentence = aggregation_sentence(graph, named.shape)
        names = column_names(graph, named.shape)
        positions = [
            *(sentence.index(f"{AGGREGATE_WORD} of ") for _ in named.shape.agg_slots),
            *(sentence.index("number of ") for _ in named.shape.count_items),
            *(sentence.index(f", by {names[c]}") for c in named.shape.group_columns),
        ]
        assert positions == sorted(positions), named.shape_id
        assert sentence.count(", by ") == len(named.shape.group_columns)


def test_same_named_keys_are_named_with_their_table(graph: Graph) -> None:
    named = next(
        each
        for each in every_shape(graph)
        if tree_key(each).startswith("customer+orders[")
        and each.shape.group_columns == (TableColumn("orders", "id"),)
        and not each.shape.agg_slots
        and not each.shape.count_items
    )
    assert aggregation_sentence(graph, named.shape).endswith(", by orders id.")
