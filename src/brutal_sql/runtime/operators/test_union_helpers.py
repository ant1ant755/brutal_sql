"""Tests for the UNION helpers (ANT-104): shapes, question words and pairs."""

import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators import (
    UnionOperator,
    is_negated,
    named_tables,
    question_parts,
    union_pairs,
    union_shape,
)
from brutal_sql.runtime.operators.test_union import (
    COMPLAINTS_EXISTS,
    ORDERS_EXISTS,
    QUESTION,
    WITH_COMPLAINTS,
    WITH_ORDERS,
    WITHOUT_COMPLAINTS,
    rooted,
    shop_graph,
    union_hint,
    union_parameters,
)
from brutal_sql.runtime.operators.union import ranked_pairs

GRAPH = shop_graph()
OPERATOR = UnionOperator(GRAPH)
HINT = union_hint(QUESTION)
JOIN_ORDERS = (
    'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = "customer"."id"'
)


def with_sql(candidate: Candidate, sql: str) -> Candidate:
    """Return the candidate with another SQL template."""
    return dataclasses.replace(candidate, sql_template=sql)


def test_a_semi_candidate_has_its_root_and_exists_tables() -> None:
    shape = union_shape(GRAPH, WITH_ORDERS)
    assert shape is not None
    assert (shape.root, shape.tables, shape.negated) == (
        "customer",
        frozenset({"orders"}),
        False,
    )


def test_an_anti_candidate_is_negated() -> None:
    shape = union_shape(GRAPH, WITHOUT_COMPLAINTS)
    assert shape is not None and shape.negated


def test_two_exists_of_one_kind_list_both_tables() -> None:
    both = rooted(f"WHERE EXISTS {ORDERS_EXISTS} AND EXISTS {COMPLAINTS_EXISTS}", "c.")
    shape = union_shape(GRAPH, both)
    assert shape is not None
    assert shape.tables == frozenset({"orders", "complaints"})


@pytest.mark.parametrize(
    "where",
    [
        f"WHERE EXISTS {ORDERS_EXISTS} AND NOT EXISTS {COMPLAINTS_EXISTS}",
        'WHERE "customer"."name" = \'Alice\'',
        f"WHERE EXISTS {ORDERS_EXISTS} OR EXISTS {COMPLAINTS_EXISTS}",
        'WHERE EXISTS (SELECT 1 FROM "shop"."orders" AS "orders" WHERE '
        '"orders"."id" IN (SELECT 1 FROM "shop"."complaints" AS "complaints"))',
        'WHERE EXISTS (SELECT 1 FROM "shop"."returns" AS "returns" WHERE true)',
        'WHERE EXISTS (SELECT 1 FROM "shop"."customer" AS "customer" WHERE true)',
        "",
    ],
)
def test_conditions_other_than_one_kind_of_exists_have_no_shape(where: str) -> None:
    assert union_shape(GRAPH, rooted(where, "c.")) is None


def test_a_join_line_has_no_shape() -> None:
    lines = WITH_ORDERS.sql_template.split("\n")
    joined = "\n".join([lines[0], lines[1], JOIN_ORDERS, lines[2]])
    assert union_shape(GRAPH, with_sql(WITH_ORDERS, joined)) is None
    left = "\n".join([lines[0], lines[1], "LEFT " + JOIN_ORDERS])
    assert union_shape(GRAPH, with_sql(WITH_ORDERS, left)) is None


def test_an_order_by_line_has_no_shape() -> None:
    ordered = WITH_ORDERS.sql_template + '\nORDER BY "customer"."id"'
    assert union_shape(GRAPH, with_sql(WITH_ORDERS, ordered)) is None


def test_an_aggregation_has_no_shape() -> None:
    aggregation = dataclasses.replace(WITH_ORDERS, shape_id=WITH_ORDERS.tree_key + "/g")
    assert union_shape(GRAPH, aggregation) is None


def test_an_open_slot_has_no_shape() -> None:
    slotted = dataclasses.replace(
        WITH_ORDERS,
        sql_template=WITH_ORDERS.sql_template.replace("SELECT 1", "SELECT {agg1}"),
        slots=("agg1",),
    )
    assert union_shape(GRAPH, slotted) is None


def test_an_output_column_of_another_table_has_no_shape() -> None:
    other = dataclasses.replace(
        WITH_ORDERS,
        sql_template=WITH_ORDERS.sql_template.replace(
            'SELECT "customer"."id"', 'SELECT "customer"."id", "orders"."id"'
        ),
        output_columns=("customer.id", "orders.id"),
    )
    assert union_shape(GRAPH, other) is None


def test_a_root_without_its_key_in_the_output_has_no_shape() -> None:
    assert (
        union_shape(GRAPH, rooted(f"WHERE EXISTS {ORDERS_EXISTS}", "c.", ("name",)))
        is None
    )


def test_a_select_that_does_not_match_the_output_columns_has_no_shape() -> None:
    swapped = with_sql(
        WITH_ORDERS,
        WITH_ORDERS.sql_template.replace('"customer"."id"', '"customer"."name"', 1),
    )
    assert union_shape(GRAPH, swapped) is None


def test_a_root_that_is_not_the_subject_has_no_shape() -> None:
    other = dataclasses.replace(WITH_ORDERS, candidate_id="customer+a/v0/r:orders")
    assert union_shape(GRAPH, other) is None


def test_a_from_alias_that_is_not_the_table_has_no_shape() -> None:
    aliased = with_sql(
        WITH_ORDERS,
        WITH_ORDERS.sql_template.replace('AS "customer"', 'AS "buyer"', 1),
    )
    assert union_shape(GRAPH, aliased) is None


def test_named_tables_reads_singular_whole_words() -> None:
    assert named_tables(GRAPH, QUESTION) == frozenset(
        {"customer", "orders", "complaints"}
    )
    assert named_tables(GRAPH, "ordered recently") == frozenset()


def test_a_name_inside_a_longer_name_counts_as_the_longer_one() -> None:
    text = "placed an order with order items"
    assert named_tables(GRAPH, text) == frozenset({"orders", "order_items"})
    assert named_tables(GRAPH, "with order items") == frozenset({"order_items"})


@pytest.mark.parametrize(
    "text", ["never made a complaint", "did not order", "didn't order", "no orders"]
)
def test_negations_are_found(text: str) -> None:
    assert is_negated(text)


@pytest.mark.parametrize("text", ["made a complaint", "nothing", "notebook", "now"])
def test_plain_words_are_not_negations(text: str) -> None:
    assert not is_negated(text)


def test_question_parts_split_at_the_or() -> None:
    assert question_parts(HINT, QUESTION) == (
        "Customers who placed an order ",
        " made a complaint",
    )


def test_question_parts_refuse_a_hint_that_does_not_fit_the_question() -> None:
    far = Hint("union", MappingProxyType({}), (MatchedWords("or", 90, 92),), "t")
    assert question_parts(far, QUESTION) is None
    assert question_parts(HINT, "short") is None


def test_union_pairs_takes_the_order_that_fits_the_question() -> None:
    pairs = union_pairs(OPERATOR, [WITH_COMPLAINTS, WITH_ORDERS], HINT, QUESTION)
    assert pairs == ((WITH_ORDERS, WITH_COMPLAINTS),)


def test_no_or_hint_gives_no_pairs() -> None:
    assert union_pairs(OPERATOR, [WITH_ORDERS, WITH_COMPLAINTS], None, QUESTION) == ()


def test_union_pairs_never_pairs_different_roots() -> None:
    orders = rooted(
        'WHERE EXISTS (SELECT 1 FROM "shop"."complaints" AS "complaints" '
        'WHERE "complaints"."order_id" = "orders"."id")',
        "orders who got complaints.",
        root="orders",
        name="o",
    )
    question = "Customers who placed an order or orders with a complaint"
    hint = union_hint(question)
    assert union_pairs(OPERATOR, [WITH_ORDERS, orders], hint, question) == ()


def ordered_and_complained(count: int) -> tuple[list, list]:
    """Return count candidates with orders and count with complaints."""
    firsts = [
        rooted(f"WHERE EXISTS {ORDERS_EXISTS}", "c.", name=f"o{n}")
        for n in range(count)
    ]
    seconds = [
        rooted(f"WHERE EXISTS {COMPLAINTS_EXISTS}", "c.", name=f"c{n}")
        for n in range(count)
    ]
    return firsts, seconds


def test_union_pairs_tries_only_the_first_three_pairs_by_rank() -> None:
    firsts, seconds = ordered_and_complained(2)
    ranked = [firsts[0], seconds[0], seconds[1], firsts[1]]
    pairs = union_pairs(OPERATOR, ranked, HINT, QUESTION)
    assert pairs == ((firsts[0], seconds[0]), (firsts[0], seconds[1]))


def test_a_fitting_pair_after_the_first_three_is_never_tried() -> None:
    firsts, seconds = ordered_and_complained(3)
    ranked = [firsts[0], firsts[1], firsts[2], seconds[0]]
    assert union_pairs(OPERATOR, ranked, HINT, QUESTION) == ()
    assert OPERATOR.applies_to(firsts[0], union_parameters(seconds[0]))


def test_ranked_pairs_go_by_the_later_rank_first() -> None:
    assert ranked_pairs(4)[:4] == [(0, 1), (0, 2), (1, 2), (0, 3)]
    assert ranked_pairs(1) == [] and ranked_pairs(0) == []
