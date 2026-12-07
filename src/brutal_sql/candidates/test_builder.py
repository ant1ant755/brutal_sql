"""Tests for build_candidates (ANT-70), on a hand-built customer/orders graph."""

import dataclasses

import pytest

from brutal_sql.candidates import (
    Candidate,
    CandidateError,
    aggregation_candidate,
    aggregation_output_columns,
    build_candidates,
    plain_candidates,
)
from brutal_sql.flow import (
    CandidateLimitError,
    NamedShape,
    find_all_join_variants,
    generate_aggregation_shapes,
    tree_key_text,
)
from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    ColumnRole,
    CountItem,
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    JoinTree,
    JoinType,
    TableColumn,
    TableType,
    TreeEdge,
)
from brutal_sql.sentences import SkeletonSentenceError

KEY, MEASURE, CATEGORY = ColumnRole.KEY, ColumnRole.MEASURE, ColumnRole.CATEGORY
ORDERS_CUSTOMER = "orders_customer_id_fkey"
COLUMNS = {
    "customer": [("id", KEY), ("country", CATEGORY)],
    "orders": [("id", KEY), ("customer_id", KEY), ("total_amount", MEASURE)],
}


def make_graph(verb: str = "placed") -> Graph:
    """customer <- orders, both entities, with the given backward verb."""
    nodes = [
        EntityNode(
            table,
            [EntityAttribute(name, name, role) for name, role in columns],
            primary_key=("id",),
            table_type=TableType.ENTITY,
        )
        for table, columns in COLUMNS.items()
    ]
    graph = Graph("shop", nodes)
    graph.add_foreign_key(
        "orders", "customer_id", "customer", "id", "placed by", verb,
        edge_id=ORDERS_CUSTOMER,
    )  # fmt: skip
    return graph


GRAPH = make_graph()


def joined_tree(join: JoinType = JoinType.INNER) -> JoinTree:
    edge = TreeEdge(
        ORDERS_CUSTOMER, "customer", "orders", join, join is not JoinType.INNER
    )
    return JoinTree("customer", ("customer", "orders"), (edge,), graph=GRAPH)


def by_id(candidates: list[Candidate]) -> dict[str, Candidate]:
    return {candidate.candidate_id: candidate for candidate in candidates}


def test_inner_tree_gives_each_subject_times_each_variant() -> None:
    key = tree_key_text(joined_tree())
    found = by_id(plain_candidates(GRAPH, joined_tree(), 1))
    assert sorted(found) == sorted(
        f"{key}/v{n}/r:{subject}"
        for n in range(3)
        for subject in ("customer", "orders")
    )
    assert found[f"{key}/v0/r:orders"].sentence == "orders placed by customer."
    assert found[f"{key}/v1/r:customer"].sentence == (
        "customer placed orders, with country."
    )


def test_plain_candidate_selects_the_variant_columns() -> None:
    key = tree_key_text(joined_tree())
    candidate = by_id(plain_candidates(GRAPH, joined_tree(), 1))[f"{key}/v1/r:customer"]
    assert candidate.output_columns == (
        "customer.id",
        "orders.id",
        "orders.customer_id",
        "customer.country",
    )
    assert candidate.sql_template.startswith(
        'SELECT "customer"."id", "orders"."id", "orders"."customer_id", '
        '"customer"."country"\n'
    )
    assert candidate.slots == () and candidate.shape_id == ""


def test_anti_tree_gives_one_subject() -> None:
    found = plain_candidates(GRAPH, joined_tree(JoinType.ANTI), 2)
    assert [c.sentence for c in found] == [
        "customer not placed orders.",
        "customer not placed orders, with country.",
    ]
    assert all(c.candidate_id.endswith("/r:customer") for c in found)


def test_aggregation_candidate_keeps_its_slots_and_shape_id() -> None:
    shape = AggregationShape(
        joined_tree(),
        (TableColumn("customer", "country"),),
        (AggSlot("agg1", "orders", "total_amount"),),
        (CountItem("orders", "id"),),
        graph=GRAPH,
    )
    key = tree_key_text(joined_tree())
    candidate = aggregation_candidate(GRAPH, NamedShape(f"{key}/g7", shape))
    assert candidate.candidate_id == f"{key}/g7/r:customer"
    assert candidate.shape_id == f"{key}/g7" and candidate.tree_key == key
    assert candidate.slots == ("agg1",)
    assert "{agg1}" in candidate.sql_template
    assert candidate.output_columns == ("customer.country", "agg1", "count_orders")
    assert candidate.sentence == (
        "customer placed orders, aggregate of total amount, number of orders, "
        "by country."
    )


def test_row_count_output_column_reads_rows() -> None:
    shape = AggregationShape(
        joined_tree(), (), (), (CountItem("orders", None),), graph=GRAPH
    )
    assert aggregation_output_columns(shape) == ("count_orders_rows",)


def test_build_counts_every_plain_and_aggregation_candidate() -> None:
    candidates = build_candidates(GRAPH, 2, 1, 1, 1)
    expected_shapes = sum(
        len(generate_aggregation_shapes(GRAPH, tree, 1, 1))
        for tree in find_all_join_variants(GRAPH, 2)
    )
    aggregations = [c for c in candidates if c.is_aggregation]
    assert len(aggregations) == expected_shapes > 0
    assert len({c.candidate_id for c in candidates}) == len(candidates)


def test_build_puts_each_tree_plain_candidates_before_its_shapes() -> None:
    ids = [c.candidate_id for c in build_candidates(GRAPH, 1, 0, 1, 0)]
    kinds = [(id_.split("[")[0], id_.split("/")[1][0]) for id_ in ids]
    assert kinds == sorted(kinds, key=lambda kind: (kind[0], kind[1] != "v"))
    assert ids[0] == "customer[]/v0/r:customer"
    assert "customer[]/g1/r:customer" in ids and "orders[]/v0/r:orders" in ids


def test_build_is_the_same_on_every_run() -> None:
    assert build_candidates(make_graph(), 2, 1, 1, 1) == build_candidates(
        make_graph(), 2, 1, 1, 1
    )


def test_estimate_over_max_candidates_raises_before_building() -> None:
    with pytest.raises(CandidateLimitError, match="max_candidates"):
        build_candidates(GRAPH, 2, 1, 1, 1, max_candidates=1)


@pytest.mark.parametrize(
    "caps", [(0, 1, 1, 1), (2, -1, 1, 1), (2, True, 1, 1), (2, 1, "1", 1)]
)
def test_bad_caps_raise(caps: tuple) -> None:
    with pytest.raises(GraphError):
        build_candidates(GRAPH, *caps)


def test_bad_max_attrs_raises_before_the_other_caps() -> None:
    with pytest.raises(GraphError, match="max_attrs"):
        build_candidates(GRAPH, 0, -1, 1, 1)


def test_not_a_graph_raises() -> None:
    with pytest.raises(CandidateError, match="not a Graph"):
        build_candidates("shop", 1, 1, 1, 1)  # type: ignore[arg-type]


def test_not_a_named_shape_raises() -> None:
    with pytest.raises(CandidateError, match="NamedShape"):
        aggregation_candidate(GRAPH, "shape")  # type: ignore[arg-type]


def test_placeholder_verb_raises() -> None:
    graph = make_graph(verb="TODO")
    with pytest.raises(SkeletonSentenceError):
        build_candidates(graph, 2, 0, 0, 0)


def test_bad_max_attrs_for_one_tree_raises() -> None:
    with pytest.raises(GraphError, match="max_attrs"):
        plain_candidates(GRAPH, joined_tree(), -1)


def test_plain_candidates_are_records() -> None:
    found = plain_candidates(GRAPH, joined_tree(), 0)
    assert all(dataclasses.is_dataclass(c) for c in found)
