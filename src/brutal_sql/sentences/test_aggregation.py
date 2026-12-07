"""Tests for aggregation sentences (ANT-69), on a hand-built graph."""

import pytest

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    ColumnRole,
    CountItem,
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    JoinType,
    TreeEdge,
)
from brutal_sql.sentences import (
    AGGREGATE_WORD,
    AggregationPhraseError,
    SentenceTemplateError,
    SkeletonSentenceError,
    aggregation_sentence,
)

KEY, DATE, MEASURE = ColumnRole.KEY, ColumnRole.DATE, ColumnRole.MEASURE
CATEGORY = ColumnRole.CATEGORY
ORDERS_CUSTOMER = "orders_customer_id_fkey"

CUSTOMER_COLUMNS = [("id", KEY), ("name", CATEGORY), ("country", CATEGORY)]
ORDERS_COLUMNS = [
    ("id", KEY),
    ("customer_id", KEY),
    ("ordered_at", DATE),
    ("total_amount", MEASURE),
    ("discount", MEASURE),
]


def node(table: str, columns: list[tuple]) -> EntityNode:
    """A node whose columns are (name, role) or (name, role, readable name)."""
    attributes = [
        EntityAttribute(column[0], column[-1] if len(column) > 2 else column[0],
                        column[1])
        for column in columns
    ]  # fmt: skip
    return EntityNode(table, attributes, primary_key=("id",))


def make_graph(customer_columns: list | None = None, verb: str = "placed") -> Graph:
    nodes = [
        node("customer", customer_columns or CUSTOMER_COLUMNS),
        node("orders", ORDERS_COLUMNS),
    ]
    graph = Graph("shop", nodes)
    graph.add_foreign_key(
        "orders", "customer_id", "customer", "id", "placed by", verb,
        edge_id=ORDERS_CUSTOMER,
    )  # fmt: skip
    return graph


GRAPH = make_graph()


def joined_tree(graph: Graph = GRAPH, join: JoinType = JoinType.INNER) -> JoinTree:
    edge = TreeEdge(
        ORDERS_CUSTOMER, "customer", "orders", join, join is not JoinType.INNER
    )
    return JoinTree("customer", ("customer", "orders"), (edge,), graph=graph)


def shape(
    groups: tuple = (),
    slots: tuple = (),
    counts: tuple = (),
    graph: Graph = GRAPH,
    tree: JoinTree | None = None,
) -> AggregationShape:
    tree = tree or joined_tree(graph)
    return AggregationShape(tree, groups, slots, counts, graph=graph)


TOTAL_SLOT = AggSlot("agg1", "orders", "total_amount")
ORDERS_COUNT = CountItem("orders", "id")


def test_dod_example_sentence() -> None:
    example = shape((("customer", "country"),), (TOTAL_SLOT,), (ORDERS_COUNT,))
    assert aggregation_sentence(GRAPH, example) == (
        "customer placed orders, aggregate of total amount, number of orders, "
        "by country."
    )


def test_no_group_by_gives_no_by_phrase() -> None:
    sentence = aggregation_sentence(GRAPH, shape((), (TOTAL_SLOT,), (ORDERS_COUNT,)))
    assert (
        sentence
        == "customer placed orders, aggregate of total amount, number of orders."
    )
    assert " by " not in sentence


def test_group_by_only_gives_only_by_phrases() -> None:
    groups = (("customer", "country"), ("orders", "ordered_at"))
    sentence = aggregation_sentence(GRAPH, shape(groups))
    assert sentence == "customer placed orders, by country, by ordered at."


def test_slots_keep_their_order_before_counts() -> None:
    slots = (TOTAL_SLOT, AggSlot("agg2", "orders", "discount"))
    counts = (CountItem("customer", "id"), ORDERS_COUNT)
    sentence = aggregation_sentence(GRAPH, shape((), slots, counts))
    assert sentence == (
        "customer placed orders, aggregate of total amount, aggregate of discount, "
        "number of customer, number of orders."
    )
    assert sentence.count(f"{AGGREGATE_WORD} of ") == 2


def test_same_named_keys_are_named_with_their_table() -> None:
    by_customer = aggregation_sentence(GRAPH, shape((("customer", "id"),)))
    by_orders = aggregation_sentence(GRAPH, shape((("orders", "id"),)))
    assert by_customer == "customer placed orders, by customer id."
    assert by_orders == "customer placed orders, by orders id."


def test_prefixed_name_clashing_with_a_column_prefixes_that_column() -> None:
    groups = (("customer", "id"), ("orders", "customer_id"))
    sentence = aggregation_sentence(GRAPH, shape(groups))
    assert sentence == "customer placed orders, by customer id, by orders customer id."


def test_readable_name_from_the_graph_is_used() -> None:
    columns = [("id", KEY), ("name", CATEGORY), ("country", CATEGORY, "home_land")]
    graph = make_graph(columns)
    sentence = aggregation_sentence(
        graph, shape((("customer", "country"),), graph=graph)
    )
    assert sentence == "customer placed orders, by home land."


def test_row_count_and_other_key_counts_read_differently() -> None:
    counts = (CountItem("orders"), ORDERS_COUNT, CountItem("orders", "customer_id"))
    sentence = aggregation_sentence(GRAPH, shape((), (), counts))
    assert sentence == (
        "customer placed orders, number of orders rows, number of orders, "
        "number of distinct orders customer id."
    )


def test_single_table_shape_uses_the_table_as_skeleton() -> None:
    tree = JoinTree("orders", ("orders",), (), graph=GRAPH)
    single = shape((), (TOTAL_SLOT,), (ORDERS_COUNT,), tree=tree)
    assert aggregation_sentence(GRAPH, single) == (
        "orders, aggregate of total amount, number of orders."
    )


def test_anti_tree_keeps_its_skeleton() -> None:
    tree = joined_tree(join=JoinType.ANTI)
    anti = shape(
        (("customer", "country"),), (), (CountItem("customer", "id"),), tree=tree
    )
    assert aggregation_sentence(GRAPH, anti) == (
        "customer not placed orders, number of customer, by country."
    )


def test_not_a_graph_raises() -> None:
    with pytest.raises(AggregationPhraseError, match="not a Graph"):
        country = shape((("customer", "country"),))
        aggregation_sentence("shop", country)  # type: ignore[arg-type]


def test_not_a_shape_raises() -> None:
    with pytest.raises(AggregationPhraseError, match="not an AggregationShape"):
        aggregation_sentence(GRAPH, joined_tree())  # type: ignore[arg-type]


def test_shape_tables_missing_from_graph_raise() -> None:
    other = Graph("other", [node("customer", CUSTOMER_COLUMNS)])
    with pytest.raises(AggregationPhraseError, match="orders"):
        aggregation_sentence(other, shape((("customer", "country"),)))


def test_columns_reading_the_same_in_one_table_raise() -> None:
    columns = [("id", KEY), ("name", CATEGORY, "label"), ("country", CATEGORY, "label")]
    graph = make_graph(columns)
    with pytest.raises(AggregationPhraseError, match="read the same") as error:
        aggregation_sentence(graph, shape((("customer", "name"),), graph=graph))
    assert isinstance(error.value, SentenceTemplateError)


def test_placeholder_verb_raises_skeleton_error() -> None:
    graph = make_graph(verb="TODO")
    with pytest.raises(SkeletonSentenceError):
        aggregation_sentence(graph, shape((("customer", "country"),), graph=graph))
