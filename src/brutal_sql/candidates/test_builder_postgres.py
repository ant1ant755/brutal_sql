"""Definition of done for ANT-70: every candidate of the annotated joins_shop.

All tables, the employee self-join and its managers mirror included, with
ANT-61's caps (up to 5 tables, 2 group columns, 2 aggregates) and up to 2
attribute phrases. Never skipped: start the database with
`docker compose up -d`.
"""

from collections import Counter

import pytest

from brutal_sql.candidates import Candidate, build_candidates
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import count_aggregation_shapes, find_all_join_variants
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import Graph
from brutal_sql.sentences import attribute_variants, tree_sentences
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN

pytestmark = pytest.mark.postgres

MAX_TABLES, MAX_ATTRS, MAX_GROUPBY, MAX_AGGS = 5, 2, 2, 2


@pytest.fixture(scope="module")
def graph(joins_shop_schema: ConnectionSettings) -> Graph:
    return annotated_shop(joins_shop_schema)


@pytest.fixture(scope="module")
def candidates(graph: Graph) -> list[Candidate]:
    return build_candidates(graph, MAX_TABLES, MAX_ATTRS, MAX_GROUPBY, MAX_AGGS)


def test_every_candidate_has_a_sentence_sql_and_unique_id(
    candidates: list[Candidate],
) -> None:
    assert len(candidates) > 1000
    for candidate in candidates:
        assert candidate.sentence.strip().endswith("."), candidate.candidate_id
        assert candidate.sql_template.startswith("SELECT "), candidate.candidate_id
        assert candidate.output_columns, candidate.candidate_id
    repeated = [
        id_ for id_, n in Counter(c.candidate_id for c in candidates).items() if n > 1
    ]
    assert repeated == []


def test_ids_are_stable_across_runs(
    joins_shop_schema: ConnectionSettings, candidates: list[Candidate]
) -> None:
    fresh_graph = annotated_shop(joins_shop_schema)
    again = build_candidates(fresh_graph, MAX_TABLES, MAX_ATTRS, MAX_GROUPBY, MAX_AGGS)
    assert [c.candidate_id for c in again] == [c.candidate_id for c in candidates]
    assert again == candidates


def test_count_is_plain_sentences_times_variants_plus_shapes(
    graph: Graph, candidates: list[Candidate]
) -> None:
    plain = sum(
        len(attribute_variants(graph, tree, sentence, MAX_ATTRS))
        for tree in find_all_join_variants(graph, MAX_TABLES)
        for sentence in tree_sentences(graph, tree)
    )
    rows = count_aggregation_shapes(graph, MAX_TABLES, MAX_GROUPBY, MAX_AGGS)
    shapes = sum(row.shapes for row in rows)
    assert len(candidates) == plain + shapes
    assert sum(1 for c in candidates if not c.is_aggregation) == plain
    assert sum(1 for c in candidates if c.is_aggregation) == shapes


def test_aggregation_candidates_list_the_slots_of_their_sql(
    candidates: list[Candidate],
) -> None:
    aggregations = [c for c in candidates if c.is_aggregation]
    assert any(c.slots for c in aggregations)
    for candidate in aggregations:
        markers = SLOT_PATTERN.findall(candidate.sql_template)
        assert list(candidate.slots) == markers, candidate.candidate_id
        assert candidate.candidate_id.startswith(candidate.shape_id + "/r:")


def test_plain_candidates_have_no_slots_and_cover_the_mirror(
    candidates: list[Candidate],
) -> None:
    plain = [c for c in candidates if not c.is_aggregation]
    assert all(c.slots == () and "{agg" not in c.sql_template for c in plain)
    assert any("/r:managers" in c.candidate_id for c in candidates)
    assert any(c.candidate_id.endswith("/v0/r:customer") for c in plain)
