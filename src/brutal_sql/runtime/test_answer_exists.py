"""ANT-127: a version's [NOT] EXISTS must fit the question's negation
(answer_exists)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.answer import (
    AnswerError,
    ScoredVersion,
    choose_version,
    covers_question,
)
from brutal_sql.runtime.answer_exists import (
    CONTRADICTS,
    FITS,
    NAMED,
    exists_filters,
    exists_fit,
    main_table,
    main_tables,
    negated_tables,
    order_by_exists,
)
from brutal_sql.runtime.pipeline_model import Step, Version
from brutal_sql.runtime.test_value_unclear_comparisons import negation_graph
from brutal_sql.scoring.retrieve import Match

GRAPH = negation_graph()
S = '"shop".'


def version(root: str, tail: str = "") -> Version:
    """Return a version with no steps over a root candidate ending in tail."""
    sql = f'SELECT "{root}"."id"\nFROM {S}"{root}" AS "{root}"' + tail
    candidate = Candidate(
        candidate_id=f"{root}/v1/r:{root}",
        sentence=f"{root}.",
        sql_template=sql,
        slots=(),
        tree_key=f"{root}[]",
        shape_id="",
        output_columns=(f"{root}.id",),
    )
    return Version(candidate, (Match(candidate, 0.5, 1),), ())


def exists(table: str, negated: bool, join: str = "") -> str:
    """Return a WHERE [NOT] EXISTS tail on table, joined to join if given."""
    joined = f' JOIN {S}"{join}" AS "{join}" ON TRUE' if join else ""
    word = "NOT EXISTS" if negated else "EXISTS"
    return (
        f'\nWHERE {word} (SELECT 1 FROM {S}"{table}" AS "{table}"{joined} WHERE TRUE)'
    )


PLAIN_ORDERS = version("orders")
NO_COMPLAINTS = version("orders", exists("complaints", True))
WITH_ITEMS = version("orders", exists("order_items", False))
NO_ITEMS = version("orders", exists("order_items", True))
COMPLAINT_ROWS = version("complaints")
PRODUCTS_ORDERED = version("products", exists("order_items", False))
PRODUCTS_NEVER = version("products", exists("order_items", True))
CUSTOMERS_NO_ITEMS = version("customer", exists("orders", True, "order_items"))
CUSTOMERS_NO_ORDERS = version("customer", exists("orders", True))


def test_exists_filters_and_main_table_read_the_sql() -> None:
    sql = CUSTOMERS_NO_ITEMS.candidate.sql_template
    (only,) = exists_filters(sql)
    assert only.negated and only.table == "orders"
    assert only.joined == ("order_items",)
    assert main_table(sql) == "customer"
    assert exists_filters(PLAIN_ORDERS.candidate.sql_template) == []
    assert main_table("SELECT 1") is None


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("orders with no complaints", {"complaints"}),
        ("orders without a complaint with total amount over 7", {"complaints"}),
        ("orders with no order items", {"order_items"}),
        ("products never ordered", {"orders"}),
        ("customers who never placed orders", {"orders"}),
        ("orders never complained about after January 2026", {"complaints"}),
        ("orders with zero complaints", {"complaints"}),
    ],
)
def test_an_anti_join_phrase_negates_its_table(question: str, expected: set) -> None:
    assert negated_tables(question, GRAPH) == expected


@pytest.mark.parametrize(
    "question",
    [
        "customers with no more than 1 orders",
        "orders whose total amount is not more than 7",
        "orders not in January 2026",
        "orders not after January 2026",
        "orders that never had a total amount of at least 7",
        "orders with total amount not over 7",
        "orders with complaints",
    ],
)
def test_a_negated_comparison_or_no_negation_negates_no_table(question: str) -> None:
    assert negated_tables(question, GRAPH) == set()
    assert negated_tables(question, None) == set()


@pytest.mark.parametrize(
    ("chosen", "question"),
    [
        (COMPLAINT_ROWS, "orders with no complaints"),
        (PLAIN_ORDERS, "orders with total amount more than 7 and no complaints"),
        (PRODUCTS_ORDERED, "products without order items with unit price at least 2"),
        (NO_ITEMS, "orders costing more than 100 that have order items"),
        (CUSTOMERS_NO_ITEMS, "customers without orders"),
        (COMPLAINT_ROWS, "customers without complaints"),
    ],
)
def test_a_version_that_ignores_the_negation_contradicts(
    chosen: Version, question: str
) -> None:
    assert exists_fit(chosen, question, GRAPH) == CONTRADICTS


@pytest.mark.parametrize(
    ("chosen", "question"),
    [
        (NO_COMPLAINTS, "orders with no complaints and total amount no more than 7"),
        (PRODUCTS_NEVER, "products never ordered with unit price no less than 4"),
        (WITH_ITEMS, "orders with order items and total amount not less than 7"),
        (CUSTOMERS_NO_ORDERS, "customers without orders"),
    ],
)
def test_an_exists_the_question_names_is_named(chosen: Version, question: str) -> None:
    assert exists_fit(chosen, question, GRAPH) == NAMED


@pytest.mark.parametrize(
    ("chosen", "question"),
    [
        (WITH_ITEMS, "orders whose total amount is not more than 7"),
        (PLAIN_ORDERS, "orders whose total amount is not more than 7"),
        (NO_ITEMS, "empty orders"),
        (NO_ITEMS, "orders with no products"),
        (PLAIN_ORDERS, "orders with total amount more than 7"),
    ],
)
def test_other_versions_fit(chosen: Version, question: str) -> None:
    """A positive EXISTS the question does not name stays FITS, so a
    negated comparison still refuses it (negation_meets_exists); a NOT
    EXISTS on another table than the negated word is allowed."""
    assert exists_fit(chosen, question, GRAPH) == FITS


def test_order_by_exists_moves_contradicting_versions_last() -> None:
    scored = [
        ScoredVersion(COMPLAINT_ROWS, 0.9),
        ScoredVersion(NO_ITEMS, 0.8),
        ScoredVersion(NO_COMPLAINTS, 0.7),
    ]
    ordered = order_by_exists(scored, "orders with no complaints", GRAPH)
    assert [item.score for item in ordered] == [0.8, 0.7, 0.9]
    assert order_by_exists([], "orders", GRAPH) == []
    plain = order_by_exists(scored, "orders with total amount more than 7", GRAPH)
    assert [item.score for item in plain] == [0.9, 0.8, 0.7]


def test_bad_input_is_refused() -> None:
    with pytest.raises(AnswerError, match="Version"):
        exists_fit("version", "orders", GRAPH)  # type: ignore[arg-type]
    with pytest.raises(AnswerError, match="Version"):
        exists_fit(PLAIN_ORDERS, None, GRAPH)  # type: ignore[arg-type]
    with pytest.raises(AnswerError, match="ScoredVersion"):
        order_by_exists([PLAIN_ORDERS], "orders", GRAPH)  # type: ignore[list-item]


def test_a_named_exists_may_meet_a_negated_comparison() -> None:
    question = "orders with no complaints and total amount no more than 7"
    hints = read_hints(question)
    words = tuple(span for hint in hints for span in hint.words)
    used = Version(
        NO_COMPLAINTS.candidate, NO_COMPLAINTS.bases, (Step("where", words),)
    )
    chosen = choose_version([ScoredVersion(used, 0.5)])
    assert not covers_question(chosen, hints, [])
    assert covers_question(chosen, hints, [], exists_named=True)
    with_items = choose_version([ScoredVersion(WITH_ITEMS, 0.5)])
    plain = read_hints("orders whose total amount is not more than 7")
    assert not covers_question(with_items, plain, [], exists_named=False)


def test_main_tables_and_two_negations_need_two_not_exists() -> None:
    joined = version("customer")
    sql = joined.candidate.sql_template.replace(
        'AS "customer"', 'AS "customer"\nJOIN "shop"."orders" AS "orders" ON TRUE'
    )
    assert main_tables(sql) == {"customer", "orders"}
    assert main_tables(CUSTOMERS_NO_ITEMS.candidate.sql_template) == {"customer"}
    question = "customers with no orders and no complaints"
    assert negated_tables(question, GRAPH) == {"orders", "complaints"}
    assert exists_fit(CUSTOMERS_NO_ORDERS, question, GRAPH) == CONTRADICTS
    both = version(
        "customer",
        exists("orders", True) + exists("complaints", True).replace("\nWHERE", " AND"),
    )
    assert exists_fit(both, question, GRAPH) == NAMED
