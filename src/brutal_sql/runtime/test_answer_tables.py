"""ANT-126: a version whose [NOT] EXISTS reads a table the question does
not name is never chosen (answer_tables)."""

import pytest

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.answer import ScoredVersion
from brutal_sql.runtime.answer_tables import (
    exists_tables,
    named_versions,
    names_its_exists_tables,
)
from brutal_sql.runtime.pipeline_model import Version
from brutal_sql.scoring.retrieve import Match

ORDERS_FROM = 'FROM "shop"."orders" AS "orders"'
ITEMS_EXISTS = (
    'WHERE EXISTS (SELECT 1 FROM "shop"."order_items" AS "order_items" '
    'WHERE "order_items"."order_id" = "orders"."id")'
)
NO_ORDER_ITEMS = (
    'WHERE NOT EXISTS (SELECT 1 FROM "shop"."order_items" AS "order_items" '
    'WHERE "order_items"."product_id" = "products"."id")'
)


def version_of(name: str, sql: str) -> Version:
    """Return a version with no steps over a candidate with sql."""
    candidate = Candidate(
        candidate_id=f"{name}/v1/r:{name}",
        sentence=f"{name}.",
        sql_template=sql,
        slots=(),
        tree_key=f"{name}[]",
        shape_id="",
        output_columns=(f"{name}.id",),
    )
    return Version(candidate, (Match(candidate, 0.5, 1),), ())


ORDERS_WITH_ITEMS = version_of(
    "orders", f'SELECT "orders"."id"\n{ORDERS_FROM}\n{ITEMS_EXISTS}'
)
PLAIN_ORDERS = version_of("orders", f'SELECT "orders"."id"\n{ORDERS_FROM}')
PRODUCTS_NEVER_ORDERED = version_of(
    "products",
    'SELECT "products"."id"\nFROM "shop"."products" AS "products"\n' + NO_ORDER_ITEMS,
)


def test_exists_tables_reads_exists_and_not_exists() -> None:
    assert exists_tables(ORDERS_WITH_ITEMS.candidate.sql_template) == {"order_items"}
    assert exists_tables(PRODUCTS_NEVER_ORDERED.candidate.sql_template) == {
        "order_items"
    }


def test_exists_tables_of_sql_with_no_exists_is_empty() -> None:
    assert exists_tables(PLAIN_ORDERS.candidate.sql_template) == set()
    assert exists_tables("") == set()


def test_exists_tables_refuses_what_is_not_a_string() -> None:
    with pytest.raises(TypeError, match="sql must be a string"):
        exists_tables(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("version", "question"),
    [
        (ORDERS_WITH_ITEMS, "orders with order items"),
        (ORDERS_WITH_ITEMS, "orders that have items"),
        (PRODUCTS_NEVER_ORDERED, "products never ordered priced more than 2"),
        (PRODUCTS_NEVER_ORDERED, "products with no order items"),
        (PLAIN_ORDERS, "orders whose total amount is not more than 7"),
    ],
)
def test_a_named_exists_table_or_none_lets_the_version_through(
    version: Version, question: str
) -> None:
    assert names_its_exists_tables(version, question)


@pytest.mark.parametrize(
    ("version", "question"),
    [
        (ORDERS_WITH_ITEMS, "orders whose total amount is not more than 7"),
        (ORDERS_WITH_ITEMS, "orders who placed more than 7"),
        (PRODUCTS_NEVER_ORDERED, "products with unit price more than 2"),
    ],
)
def test_an_unnamed_exists_table_stops_the_version(
    version: Version, question: str
) -> None:
    """The "order" of order_items is the outer orders table's word, so
    "orders" alone does not name order_items."""
    assert not names_its_exists_tables(version, question)


def test_named_versions_keeps_the_order_and_drops_unnamed_ones() -> None:
    scored = [ScoredVersion(ORDERS_WITH_ITEMS, 0.9), ScoredVersion(PLAIN_ORDERS, 0.8)]
    question = "orders whose total amount is not more than 7"
    assert named_versions(scored, question) == [scored[1]]
    assert named_versions(scored, "orders with order items") == scored
    assert named_versions([], question) == []
