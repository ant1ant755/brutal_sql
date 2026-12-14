"""Definition of done for ANT-88 on joins_shop: derived-node candidates.

The annotated joins_shop is extended with its derived nodes (max_aggs=1) and
its candidates are built at 4 tables, 2 attribute phrases, 2 group columns
and 2 aggregates: 1,061 trees (835 with a derived node) and 184,320
candidates, in about 10 s. At 5 tables the run is over 1,000,000
candidates, more than the default max_candidates. Never skipped: start the
database with `docker compose up -d`.
"""

import pytest

from brutal_sql.candidates import (
    Candidate,
    build_candidates,
    candidate_trees,
    check_candidates,
    describe_check,
)
from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow.aggregation_shapes import tree_key_text
from brutal_sql.flow.test_golden_count_postgres import annotated_shop
from brutal_sql.graph import (
    Graph,
    JoinType,
    canonical_key,
    derived_canonical_key,
    filtering_derived_nodes,
    generate_derived_nodes,
    generate_value_slot_variants,
    repeats_its_source,
)
from brutal_sql.sentences import value_slot_sentences
from brutal_sql.sentences.test_derived import one_edge_tree

pytestmark = pytest.mark.postgres

MAX_TABLES = 4
CANDIDATE_COUNT = 179_274


@pytest.fixture(scope="module")
def extended(joins_shop_schema: ConnectionSettings) -> Graph:
    """The annotated joins_shop with its derived nodes."""
    return generate_derived_nodes(annotated_shop(joins_shop_schema), 1)


@pytest.fixture(scope="module")
def candidates(extended: Graph) -> list[Candidate]:
    """Every candidate of the extended joins_shop at the test's caps."""
    return build_candidates(extended, MAX_TABLES, 2, 2, 2)


def test_extended_joins_shop_has_no_sentence_collisions(
    candidates: list[Candidate],
) -> None:
    check = check_candidates(candidates)
    assert check.collision_count == 0, describe_check(check, examples=20)
    assert check.duplicates_dropped == 0
    assert len(check.candidates) == CANDIDATE_COUNT


def test_derived_candidates_are_built_and_phrased(
    candidates: list[Candidate],
) -> None:
    sentences = {candidate.sentence for candidate in candidates}
    assert "customer with number of orders." in sentences
    assert "customer with number of orders, including none." in sentences
    assert not any("summarise" in sentence for sentence in sentences)


def test_anti_summary_is_not_a_separate_candidate(
    extended: Graph, candidates: list[Candidate]
) -> None:
    summary = one_edge_tree(extended, "orders_by_customer", JoinType.ANTI)
    orders = one_edge_tree(extended, "orders", JoinType.ANTI)
    tree_keys = {candidate.tree_key for candidate in candidates}
    assert tree_key_text(summary) not in tree_keys
    assert tree_key_text(orders) in tree_keys


def test_a_filtering_summary_stays_only_when_its_source_is_in_the_tree(
    extended: Graph,
) -> None:
    trees = candidate_trees(extended, MAX_TABLES)
    keys = {canonical_key(tree) for tree in trees}
    kept = [tree for tree in trees if filtering_derived_nodes(extended, tree)]
    for tree in kept:
        assert derived_canonical_key(extended, tree) not in keys
        for name in filtering_derived_nodes(extended, tree):
            source = extended.get_node(name).derived_from.source_table
            assert source in tree.tables, tree
        assert not repeats_its_source(extended, tree), tree


def test_value_slot_sentences_collide_with_nothing(
    extended: Graph, candidates: list[Candidate]
) -> None:
    trees = candidate_trees(extended, MAX_TABLES)
    variants = generate_value_slot_variants(extended, trees)
    sentences = [
        each.sentence
        for variant in variants
        for each in value_slot_sentences(extended, variant)
    ]
    assert len(sentences) > 100
    assert len(set(sentences)) == len(sentences)
    assert not set(sentences) & {candidate.sentence for candidate in candidates}
