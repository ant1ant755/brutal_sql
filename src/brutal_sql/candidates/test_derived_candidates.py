"""Candidates over a graph extended with derived nodes (ANT-88), no database."""

import pytest

from brutal_sql.candidates import (
    Caps,
    build_candidates,
    candidate_trees,
    check_candidates,
    plan_candidates,
)
from brutal_sql.flow import find_all_join_variants
from brutal_sql.graph import GraphError, JoinType, canonical_key
from brutal_sql.sentences.test_derived_sentences import (
    GRAPH,
    base_shop,
    one_edge_tree,
)

CAPS = Caps(2, 1, 1, 1, 100_000)
ANTI_SUMMARY = one_edge_tree(GRAPH, "orders_by_customer", JoinType.ANTI)
ANTI_ORDERS = one_edge_tree(GRAPH, "orders", JoinType.ANTI)


def built() -> list:
    return build_candidates(GRAPH, *CAPS)


def test_anti_summary_is_not_a_separate_candidate() -> None:
    keys = {canonical_key(tree) for tree in candidate_trees(GRAPH, 2)}
    assert canonical_key(ANTI_SUMMARY) not in keys
    assert canonical_key(ANTI_ORDERS) in keys
    sentences = [c.sentence for c in built()]
    assert sentences.count("customer not placed orders.") == 1
    assert not any(
        "orders_by_customer(" in c.tree_key and ":anti:" in c.tree_key for c in built()
    )


def test_anti_summary_is_still_a_join_variant() -> None:
    keys = {canonical_key(tree) for tree in find_all_join_variants(GRAPH, 2)}
    assert canonical_key(ANTI_SUMMARY) in keys


def test_derived_examples_are_candidate_sentences() -> None:
    sentences = {c.sentence for c in built()}
    assert "customer with number of orders." in sentences
    assert "customer with number of orders, including none." in sentences
    assert not any("summarise" in sentence for sentence in sentences)


def test_trees_with_derived_agg_slots_are_left_out() -> None:
    assert not any("__total_amount" in c.tree_key for c in built())
    assert any(
        "__total_amount" in "".join(t.tables) for t in find_all_join_variants(GRAPH, 2)
    )


def test_planned_count_equals_the_built_count() -> None:
    planned = plan_candidates(GRAPH, CAPS)
    total = sum(tree.plain_count + len(tree.shapes) for tree in planned)
    assert total == len(built())


def test_derived_candidates_have_no_collisions() -> None:
    check = check_candidates(build_candidates(GRAPH, 3, 2, 2, 2))
    assert check.collision_count == 0


def test_base_graph_trees_are_the_join_variants() -> None:
    graph = base_shop()
    assert candidate_trees(graph, 3) == find_all_join_variants(graph, 3)


@pytest.mark.parametrize("max_tables", [0, -1, "2", True])
def test_candidate_trees_rejects_a_bad_max_tables(max_tables: object) -> None:
    with pytest.raises(GraphError):
        candidate_trees(GRAPH, max_tables)
