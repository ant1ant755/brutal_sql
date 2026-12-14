"""Queries for every new M4 candidate of a graph, ready to run (ANT-90 tests).

A Probe is one query: a label naming what it runs (a candidate id, a
value-slot variant, a recursive template), the tree key it belongs to, the
SQL with every {aggN} filled with SUM, and its bound parameters. Value slots
are filled with "> 0"; recursive templates with a key that has rows.
"""

from typing import NamedTuple

from brutal_sql.candidates import (
    Candidate,
    build_candidates,
    candidate_trees,
    fill_recursive_candidate,
    recursive_candidates,
)
from brutal_sql.flow import find_all_join_variants, tree_key_text
from brutal_sql.graph import (
    Graph,
    JoinTree,
    RecursiveDirection,
    contradicts_its_source,
    generate_value_slot_variants,
    has_derived_node,
)
from brutal_sql.sentences.test_derived import GRAPH
from brutal_sql.sql import (
    FilledQuery,
    build_join_sql,
    build_value_slot_sql,
    fill_value_slots,
)
from brutal_sql.sql.aggregation_builder import SLOT_PATTERN

SUM = "SUM"
RECURSIVE_KEYS = {RecursiveDirection.BELOW: 1, RecursiveDirection.ABOVE: 3}
"""Ada (1) has people under her; Linus (3) has people above him."""


class Probe(NamedTuple):
    """One query to run: what it is, its tree key, SQL and parameters."""

    label: str
    tree_key: str
    sql: str
    parameters: dict[str, object]


def with_sum(sql: str) -> str:
    """sql with every {aggN} slot filled with SUM."""
    return SLOT_PATTERN.sub(SUM, sql)


def derived_trees(graph: Graph, trees: list[JoinTree]) -> list[JoinTree]:
    """The trees that hold a derived node."""
    return [tree for tree in trees if has_derived_node(graph, tree)]


def candidate_probes(graph: Graph, caps: tuple) -> list[Probe]:
    """One probe per candidate built on a tree with a derived node."""
    keys = {
        tree_key_text(t) for t in derived_trees(graph, candidate_trees(graph, caps[0]))
    }
    candidates: list[Candidate] = build_candidates(graph, *caps)
    return [
        Probe(c.candidate_id, c.tree_key, with_sum(c.sql_template), {})
        for c in candidates
        if c.tree_key in keys
    ]


def value_slot_probes(graph: Graph, trees: list[JoinTree]) -> list[Probe]:
    """One probe per value-slot variant of trees, filled with > 0."""
    probes = []
    for variant in generate_value_slot_variants(graph, trees):
        slot = variant.value_slots[0]
        template = build_value_slot_sql(graph, variant)
        query = fill_value_slots(template, {"op1": ">", "value1": 0})
        key = tree_key_text(variant.tree)
        label = f"{key}/value:{slot.column}"
        probes.append(Probe(label, key, with_sum(query.sql), query.parameters))
    return probes


def recursive_probes(graph: Graph) -> list[Probe]:
    """One probe per recursive template, with a key that has rows."""
    probes = []
    for candidate in recursive_candidates(graph):
        value = RECURSIVE_KEYS[candidate.direction]
        query: FilledQuery = fill_recursive_candidate(candidate, value)
        candidate_id = candidate.candidate_id
        probes.append(Probe(candidate_id, candidate_id, query.sql, query.parameters))
    return probes


def tree_probes(graph: Graph, trees: list[JoinTree]) -> list[Probe]:
    """One probe per tree: its join SQL, every AGG slot filled with SUM."""
    probes = []
    for tree in trees:
        key = tree_key_text(tree)
        probes.append(Probe(key, key, with_sum(build_join_sql(graph, tree)), {}))
    return probes


def deferred_probes(graph: Graph, max_tables: int) -> list[Probe]:
    """The join SQL of each derived tree that candidate_trees leaves out.

    Those are the trees with an AGG-slot summary (not candidates until M5)
    and the duplicate filtering-summary trees. Run for errors only.
    """
    kept = {tree_key_text(tree) for tree in candidate_trees(graph, max_tables)}
    every = derived_trees(graph, find_all_join_variants(graph, max_tables))
    return tree_probes(graph, [t for t in every if tree_key_text(t) not in kept])


def new_candidate_probes(graph: Graph, caps: tuple) -> list[Probe]:
    """Every new candidate: derived candidates, value slots, recursive.

    Value-slot variants come from every derived join tree that can return a
    row: a filter on a summary is new even where the plain tree reads as its
    source's, but not where the summary contradicts its source.
    """
    every = derived_trees(graph, find_all_join_variants(graph, caps[0]))
    trees = [tree for tree in every if not contradicts_its_source(graph, tree)]
    return (
        candidate_probes(graph, caps)
        + value_slot_probes(graph, trees)
        + recursive_probes(graph)
    )


def test_probes_fill_every_slot() -> None:
    probes = new_candidate_probes(GRAPH, (2, 1, 1, 1, 100_000))
    assert probes
    assert not any("{agg" in p.sql or "{op" in p.sql for p in probes)
    assert any(p.parameters == {"value1": 0} for p in probes)


def test_deferred_probes_hold_agg_slot_summaries() -> None:
    probes = deferred_probes(GRAPH, 2)
    assert probes
    keys = {p.tree_key for p in probes}
    assert any("orders_by_customer__total_amount" in key for key in keys)
    assert any(
        "orders_by_customer(customer_id)->customer(id):anti:" in key for key in keys
    )
    assert any(f"{SUM}(" in p.sql for p in probes)


def test_with_sum_leaves_other_text_alone() -> None:
    assert with_sum("SELECT {agg1}(x), {op1}") == "SELECT SUM(x), {op1}"
