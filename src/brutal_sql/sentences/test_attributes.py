"""Tests for attribute phrases on skeleton sentences (ANT-68), hand-built graph."""

from collections.abc import Callable

import pytest

from brutal_sql.graph import (
    ColumnRole,
    EntityAttribute,
    EntityNode,
    Graph,
    JoinTree,
    JoinTreeError,
    JoinType,
    TableColumn,
    TreeEdge,
)
from brutal_sql.sentences import (
    AttributePhraseError,
    SentenceTemplateError,
    attribute_variants,
    key_columns,
    phrasable_columns,
    skeleton_sentence,
)

KEY, DATE, MEASURE = ColumnRole.KEY, ColumnRole.DATE, ColumnRole.MEASURE
CATEGORY, TEXT = ColumnRole.CATEGORY, ColumnRole.TEXT
ORDERS_CUSTOMER = "orders_customer_id_fkey"

CUSTOMER_COLUMNS = [("id", KEY), ("name", CATEGORY), ("country", CATEGORY)]
ORDERS_COLUMNS = [
    ("id", KEY),
    ("customer_id", KEY),
    ("ordered_at", DATE),
    ("total_amount", MEASURE),
    ("note", TEXT),
    ("source", None),
]


def node(table: str, columns: list[tuple[str, ColumnRole | None]]) -> EntityNode:
    attributes = [EntityAttribute(name, name, role) for name, role in columns]
    return EntityNode(table, attributes, primary_key=("id",))


def make_graph(customer_columns: list | None = None) -> Graph:
    nodes = [
        node("customer", customer_columns or CUSTOMER_COLUMNS),
        node("orders", ORDERS_COLUMNS),
    ]
    graph = Graph("shop", nodes)
    graph.add_foreign_key(
        "orders", "customer_id", "customer", "id", "placed by", "placed",
        edge_id=ORDERS_CUSTOMER,
    )  # fmt: skip
    return graph


GRAPH = make_graph()


def customer_orders(join_type: JoinType, graph: Graph = GRAPH) -> JoinTree:
    wrapped = join_type in (JoinType.ANTI, JoinType.SEMI)
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", join_type, wrapped)
    return JoinTree("customer", ("customer", "orders"), (edge,), graph=graph)


def variants(tree: JoinTree, max_attrs: int, graph: Graph = GRAPH) -> list:
    return attribute_variants(graph, tree, skeleton_sentence(graph, tree), max_attrs)


def test_dod_customer_anti_orders_variants() -> None:
    result = variants(customer_orders(JoinType.ANTI), 2)
    assert [v.sentence for v in result] == [
        "customer not placed orders.",
        "customer not placed orders, with name.",
        "customer not placed orders, with country.",
        "customer not placed orders, with name, with country.",
    ]
    assert [v.variant_id for v in result] == ["_v0", "_v1", "_v2", "_v3"]


def test_dod_variant_selects_keys_and_exactly_its_attribute_columns() -> None:
    result = variants(customer_orders(JoinType.ANTI), 2)
    key = TableColumn("customer", "id")
    name, country = TableColumn("customer", "name"), TableColumn("customer", "country")
    assert [v.columns for v in result] == [
        (key,),
        (key, name),
        (key, country),
        (key, name, country),
    ]


def test_dod_five_phrasable_columns_cap_three_gives_26() -> None:
    tree = customer_orders(JoinType.INNER)
    assert len(phrasable_columns(GRAPH, tree)) == 5
    result = variants(tree, 3)
    assert len(result) == 1 + 5 + 10 + 10 == 26
    assert len({v.sentence for v in result}) == 26
    assert [v.variant_id for v in result] == [f"_v{n}" for n in range(26)]


def test_variants_come_by_size_in_a_stable_order() -> None:
    tree = customer_orders(JoinType.INNER)
    sizes = [v.sentence.count(", ") for v in variants(tree, 3)]
    assert sizes == sorted(sizes)
    assert variants(tree, 3) == variants(tree, 3)


@pytest.mark.parametrize("join_type", [JoinType.ANTI, JoinType.SEMI])
def test_dod_no_key_or_branch_column_is_phrased(join_type: JoinType) -> None:
    tree = customer_orders(join_type)
    result = variants(tree, 5)
    assert len(result) == 4
    phrased = {c for v in result for c in v.columns} - set(key_columns(GRAPH, tree))
    assert phrased == {
        TableColumn("customer", "name"),
        TableColumn("customer", "country"),
    }
    for v in result:
        for word in ("with id", "ordered at", "total amount", "note", "customer id"):
            assert word not in v.sentence


def test_key_and_roleless_columns_are_never_phrased_in_an_inner_tree() -> None:
    tree = customer_orders(JoinType.INNER)
    sentences = " ".join(v.sentence for v in variants(tree, 5))
    assert "with id" not in sentences and "customer id" not in sentences
    assert "source" not in sentences
    assert TableColumn("orders", "source") not in phrasable_columns(GRAPH, tree)


def test_date_column_gets_on_and_underscores_read_as_spaces() -> None:
    tree = customer_orders(JoinType.INNER)
    sentences = [v.sentence for v in variants(tree, 1)]
    assert "customer placed orders, on ordered at." in sentences
    assert "customer placed orders, with total amount." in sentences
    assert "customer placed orders, with note." in sentences


def test_key_columns_of_every_output_table_are_selected() -> None:
    tree = customer_orders(JoinType.INNER)
    keys = (
        TableColumn("customer", "id"),
        TableColumn("orders", "id"),
        TableColumn("orders", "customer_id"),
    )
    assert all(v.columns[:3] == keys for v in variants(tree, 2))


def test_readable_name_comes_from_the_graph_attribute() -> None:
    attributes = [
        EntityAttribute("id", "id", KEY),
        EntityAttribute("total_amount", "order total", MEASURE),
    ]
    graph = Graph("shop", [EntityNode("orders", attributes)])
    tree = JoinTree("orders", ("orders",), (), graph=graph)
    sentences = [v.sentence for v in variants(tree, 1, graph)]
    assert "orders, with order total." in sentences


def test_clashing_readable_names_are_named_with_their_table() -> None:
    graph = make_graph([("id", KEY), ("note", TEXT)])
    tree = customer_orders(JoinType.INNER, graph)
    sentences = [v.sentence for v in variants(tree, 1, graph)]
    assert "customer placed orders, with customer note." in sentences
    assert "customer placed orders, with orders note." in sentences


def test_max_attrs_zero_gives_only_the_bare_sentence() -> None:
    result = variants(customer_orders(JoinType.ANTI), 0)
    assert [(v.variant_id, v.sentence) for v in result] == [
        ("_v0", "customer not placed orders.")
    ]


def test_max_attrs_above_the_column_count_gives_every_subset() -> None:
    assert len(variants(customer_orders(JoinType.INNER), 50)) == 2**5


def test_a_tree_with_no_phrasable_column_gives_only_v0() -> None:
    graph = make_graph([("id", KEY)])
    tree = customer_orders(JoinType.ANTI, graph)
    assert [v.variant_id for v in variants(tree, 3, graph)] == ["_v0"]


@pytest.mark.parametrize("max_attrs", [-1, -5])
def test_dod_negative_max_attrs_raises(max_attrs: int) -> None:
    with pytest.raises(AttributePhraseError, match="max_attrs"):
        variants(customer_orders(JoinType.ANTI), max_attrs)


@pytest.mark.parametrize("max_attrs", [True, 1.0, "2", None])
def test_non_integer_max_attrs_raises(max_attrs: object) -> None:
    with pytest.raises(AttributePhraseError, match="max_attrs"):
        variants(customer_orders(JoinType.ANTI), max_attrs)  # type: ignore[arg-type]


@pytest.mark.parametrize("sentence", ["", ".", "  ", "customer", None, 3])
def test_sentence_without_words_or_full_stop_raises(sentence: object) -> None:
    tree = customer_orders(JoinType.ANTI)
    with pytest.raises(AttributePhraseError, match="sentence"):
        attribute_variants(GRAPH, tree, sentence, 1)  # type: ignore[arg-type]


def test_wrong_graph_or_tree_raises() -> None:
    tree = customer_orders(JoinType.ANTI)
    with pytest.raises(AttributePhraseError, match="not a Graph"):
        attribute_variants("graph", tree, "x.", 1)  # type: ignore[arg-type]
    with pytest.raises(AttributePhraseError, match="not a JoinTree"):
        attribute_variants(GRAPH, "tree", "x.", 1)  # type: ignore[arg-type]


def test_tree_of_tables_missing_from_graph_raises() -> None:
    other = Graph("shop", [node("orders", ORDERS_COLUMNS)])
    tree = customer_orders(JoinType.ANTI)
    with pytest.raises(AttributePhraseError, match="customer"):
        attribute_variants(other, tree, "customer not placed orders.", 1)


def test_attribute_phrase_error_is_a_sentence_template_error() -> None:
    assert issubclass(AttributePhraseError, SentenceTemplateError)
    assert issubclass(AttributePhraseError, ValueError)


@pytest.mark.parametrize("columns_of", [key_columns, phrasable_columns])
def test_column_lists_of_something_that_is_not_a_tree_raise(
    columns_of: Callable[[Graph, JoinTree], list[TableColumn]],
) -> None:
    with pytest.raises(JoinTreeError):
        columns_of(GRAPH, "tree")  # type: ignore[arg-type]


def test_key_columns_skip_branch_tables() -> None:
    assert key_columns(GRAPH, customer_orders(JoinType.ANTI)) == [
        TableColumn("customer", "id")
    ]
