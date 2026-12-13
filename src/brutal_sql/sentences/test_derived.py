"""Sentences for join trees with derived nodes (ANT-88), no database.

The shop is customer <- orders <- order_items and customer <- complaints, with
real verbs, extended with its derived nodes (orders_by_customer, ...).
"""

import pytest

from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    JoinType,
    TableColumn,
    TableType,
    TreeEdge,
    generate_derived_nodes,
)
from brutal_sql.sentences import (
    SkeletonSentenceError,
    attribute_variants,
    derived_column_phrase,
    derived_edge_phrase,
    derived_items_phrase,
    phrasable_columns,
    skeleton_sentence,
    summary_columns,
    tree_sentences,
)
from brutal_sql.sentences.derived import is_derived_table

KEY, MEASURE, TEXT = ColumnRole.KEY, ColumnRole.MEASURE, ColumnRole.TEXT
VERBS = {
    "orders": ("placed by", "placed"),
    "complaints": ("filed by", "filed"),
    "order_items": ("part of", "contains"),
}


def entity(name: str, *columns: tuple[str, ColumnRole]) -> EntityNode:
    """An entity table with an id key and the given columns."""
    attributes = [EntityAttribute("id", "id", KEY)]
    attributes += [EntityAttribute(c, c.replace("_", " "), r) for c, r in columns]
    return EntityNode(
        name, attributes, table_type=TableType.ENTITY, primary_key=("id",)
    )


def base_shop() -> Graph:
    """The annotated shop, without derived nodes."""
    graph = Graph(
        "shop",
        [
            entity("customer", ("name", TEXT)),
            entity("orders", ("customer_id", KEY), ("total_amount", MEASURE)),
            entity("complaints", ("customer_id", KEY)),
            entity("order_items", ("order_id", KEY)),
        ],
    )
    for source, key, target in [
        ("orders", "customer_id", "customer"),
        ("complaints", "customer_id", "customer"),
        ("order_items", "order_id", "orders"),
    ]:
        forward, backward = VERBS[source]
        edge_id = f"{source}({key})->{target}(id)"
        graph.add_foreign_key(
            source, key, target, "id", forward, backward, edge_id=edge_id
        )
    return graph


def derived_shop(max_aggs: int = 1) -> Graph:
    """The shop with its derived nodes for max_aggs."""
    return generate_derived_nodes(base_shop(), max_aggs)


def edge_to(graph: Graph, parent: str, child: str, join_type: JoinType) -> TreeEdge:
    """The tree edge parent -> child of join_type, wrapped for ANTI/SEMI."""
    edge_id = next(
        e.edge_id for e in graph.get_node(parent).edges if e.target_table == child
    )
    wrapped = join_type in (JoinType.ANTI, JoinType.SEMI)
    return TreeEdge(edge_id, parent, child, join_type, wrapped)


def one_edge_tree(
    graph: Graph, child: str, join_type: JoinType = JoinType.INNER
) -> JoinTree:
    """customer -> child with one edge of join_type."""
    edge = edge_to(graph, "customer", child, join_type)
    return JoinTree("customer", ("customer", child), (edge,), graph=graph)


GRAPH = derived_shop()


def test_inner_derived_node_reads_number_of_source() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer")
    assert skeleton_sentence(GRAPH, tree) == "customer with number of orders."


def test_agg_slot_column_reads_aggregate_of_column_of_source() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer__total_amount")
    assert (
        skeleton_sentence(GRAPH, tree)
        == "customer with aggregate of total amount of orders."
    )


def test_left_derived_node_reads_including_none() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.LEFT)
    assert (
        skeleton_sentence(GRAPH, tree)
        == "customer with number of orders, including none."
    )


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_filtering_derived_node_reads_as_its_source(join_type: JoinType) -> None:
    derived = one_edge_tree(GRAPH, "orders_by_customer", join_type)
    source = one_edge_tree(GRAPH, "orders", join_type)
    assert skeleton_sentence(GRAPH, derived) == skeleton_sentence(GRAPH, source)
    assert "summarised" not in skeleton_sentence(GRAPH, derived)


def test_anti_derived_node_reads_customer_not_placed_orders() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.ANTI)
    assert skeleton_sentence(GRAPH, tree) == "customer not placed orders."


def test_derived_node_inside_an_anti_branch_reads_as_its_source() -> None:
    edges = (
        edge_to(GRAPH, "customer", "orders", JoinType.ANTI),
        edge_to(GRAPH, "orders", "order_items_by_order", JoinType.INNER),
    )
    tables = ("customer", "orders", "order_items_by_order")
    tree = JoinTree("customer", tables, edges, graph=GRAPH)
    assert skeleton_sentence(GRAPH, tree) == (
        "customer not placed orders contains order items."
    )


def test_derived_root_is_read_from_its_key_table() -> None:
    edges = (
        edge_to(GRAPH, "orders_by_customer", "customer", JoinType.INNER),
        edge_to(GRAPH, "customer", "complaints", JoinType.LEFT),
    )
    tables = ("orders_by_customer", "customer", "complaints")
    tree = JoinTree("orders_by_customer", tables, edges, graph=GRAPH)
    assert skeleton_sentence(GRAPH, tree) == (
        "customer, with complaints filed if any and customer with number of orders."
    )


def test_inner_tree_never_takes_a_derived_node_as_subject() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer")
    assert tree_sentences(GRAPH, tree) == ["customer with number of orders."]


def test_two_items_are_joined_with_and() -> None:
    graph = derived_shop(2)
    tree = one_edge_tree(graph, "orders_by_customer__count__total_amount")
    assert skeleton_sentence(graph, tree) == (
        "customer with number of orders and aggregate of total amount of orders."
    )
    assert derived_items_phrase(graph, "orders_by_customer") == "number of orders"


def test_tree_without_derived_nodes_is_unchanged() -> None:
    tree = one_edge_tree(GRAPH, "orders", JoinType.LEFT)
    assert skeleton_sentence(GRAPH, tree) == "customer, with orders placed if any."


def test_derived_columns_are_selected_but_never_phrased() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer")
    count = TableColumn("orders_by_customer", "count_orders")
    assert summary_columns(GRAPH, tree) == [count]
    assert phrasable_columns(GRAPH, tree) == [TableColumn("customer", "name")]
    variants = attribute_variants(GRAPH, tree, skeleton_sentence(GRAPH, tree), 1)
    assert [v.sentence for v in variants] == [
        "customer with number of orders.",
        "customer with number of orders, with name.",
    ]
    assert all(count in variant.columns for variant in variants)


def test_plain_tree_has_no_summary_columns() -> None:
    assert summary_columns(GRAPH, one_edge_tree(GRAPH, "orders")) == []


@pytest.mark.parametrize(
    "column",
    [
        TableColumn("orders_by_customer", "customer_id"),
        TableColumn("orders_by_customer", "missing"),
        TableColumn("orders", "total_amount"),
        TableColumn("nowhere", "id"),
    ],
)
def test_column_phrase_needs_a_count_or_agg_column(column: TableColumn) -> None:
    with pytest.raises(SkeletonSentenceError):
        derived_column_phrase(GRAPH, column)


@pytest.mark.parametrize("bad", [None, "orders_by_customer.count_orders"])
def test_column_phrase_rejects_wrong_inputs(bad: object) -> None:
    with pytest.raises(SkeletonSentenceError):
        derived_column_phrase(GRAPH, bad)
    with pytest.raises(SkeletonSentenceError):
        derived_column_phrase(bad, TableColumn("orders_by_customer", "count_orders"))


def test_items_phrase_rejects_a_plain_table() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a derived node"):
        derived_items_phrase(GRAPH, "orders")


def test_derived_edge_phrase_is_none_for_a_plain_child() -> None:
    tree = one_edge_tree(GRAPH, "orders")
    assert derived_edge_phrase(GRAPH, tree, tree.edges[0], "customer") is None


def test_derived_edge_phrase_for_a_derived_child() -> None:
    tree = one_edge_tree(GRAPH, "orders_by_customer", JoinType.LEFT)
    phrase = derived_edge_phrase(GRAPH, tree, tree.edges[0], "customer")
    assert phrase == "customer with number of orders, including none"


def test_is_derived_table() -> None:
    assert is_derived_table(GRAPH, "orders_by_customer")
    assert not is_derived_table(GRAPH, "orders")
    assert not is_derived_table(GRAPH, "nowhere")
