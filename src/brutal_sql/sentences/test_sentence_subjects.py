"""Tests for sentence_subjects (ANT-70): the tables tree_sentences walks from."""

import logging

import pytest

from brutal_sql.graph import JoinType, TableType, TreeEdge
from brutal_sql.sentences import SkeletonSentenceError, sentence_subjects
from brutal_sql.sentences.test_tree_sentences import (
    CUSTOMER_ORDERS,
    GRAPH,
    ORDERS_CUSTOMER,
    ORDERS_PRODUCTS,
    make_graph,
    tree,
)

LOGGER_NAME = "brutal_sql.sentences.skeleton"


def test_inner_tree_gives_its_entity_tables_root_first() -> None:
    edges = [TreeEdge(ORDERS_CUSTOMER, "orders", "customer"), ORDERS_PRODUCTS]
    assert sentence_subjects(GRAPH, tree("orders", edges)) == ["orders", "customer"]


def test_anti_tree_gives_only_its_root() -> None:
    edge = TreeEdge(ORDERS_CUSTOMER, "customer", "orders", JoinType.ANTI, True)
    assert sentence_subjects(GRAPH, tree("customer", [edge])) == ["customer"]


def test_no_entity_table_falls_back_to_the_root_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = make_graph(dict.fromkeys(["customer", "orders", "products"]))
    with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
        subjects = sentence_subjects(graph, tree("customer", [CUSTOMER_ORDERS], graph))
    assert subjects == ["customer"]
    assert "no entity table" in caplog.text


def test_dimension_root_is_not_a_subject() -> None:
    graph = make_graph(
        {
            "customer": TableType.DIMENSION,
            "orders": TableType.ENTITY,
            "products": TableType.DIMENSION,
        }
    )
    subjects = sentence_subjects(graph, tree("customer", [CUSTOMER_ORDERS], graph))
    assert subjects == ["orders"]


def test_wrong_types_raise() -> None:
    with pytest.raises(SkeletonSentenceError, match="not a Graph"):
        sentence_subjects("graph", tree("customer", []))  # type: ignore[arg-type]
    with pytest.raises(SkeletonSentenceError, match="not a JoinTree"):
        sentence_subjects(GRAPH, "tree")  # type: ignore[arg-type]
