"""Tests for the ratio operator (ANT-102), on a hand-built shop graph."""

import dataclasses
from types import MappingProxyType

import pytest

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime import OperatorRegistry, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operator import OperatorError
from brutal_sql.runtime.operators import (
    RatioOperator,
    percent_hint,
    ratio_expression,
    wants_percent,
)
from brutal_sql.runtime.operators.ratio_sql import replace_select_item
from brutal_sql.runtime.operators.ratio_words import plural, says_by

ORDERS_FROM = 'FROM "shop"."orders" AS "orders"'
LEFT_COMPLAINTS = (
    'LEFT JOIN "shop"."complaints" AS "complaints" ON '
    '"complaints"."order_id" = "orders"."id"'
)
JOIN_CUSTOMER = (
    'JOIN "shop"."customer" AS "customer" ON "customer"."id" = "orders"."customer_id"'
)
KEY, MEASURE = ColumnRole.KEY, ColumnRole.MEASURE
COUNT = 'COUNT(DISTINCT "orders"."id")'
SUM = 'SUM("orders"."total_amount")'


def attribute(name: str, role: ColumnRole) -> EntityAttribute:
    """Return an attribute whose readable name is its own name."""
    return EntityAttribute(name, name, role)


TABLE_COLUMNS = {
    "orders": {"id": KEY, "customer_id": KEY, "total_amount": MEASURE},
    "customer": {"id": KEY, "country": ColumnRole.CATEGORY},
    "complaints": {"id": KEY, "order_id": KEY},
    "order_items": {"id": KEY, "order_id": KEY, "quantity": MEASURE},
}
"""Each table's columns and roles; "id" is every table's primary key."""


def shop_graph() -> Graph:
    """Return orders, customer (country), complaints and order_items, linked."""
    nodes = [
        EntityNode(
            table,
            [attribute(name, role) for name, role in columns.items()],
            primary_key=("id",),
        )
        for table, columns in TABLE_COLUMNS.items()
    ]
    graph = Graph("shop", nodes)
    graph.add_foreign_key("orders", "customer_id", "customer", "id", "a", "b")
    graph.add_foreign_key(
        "complaints", "order_id", "orders", "id", "c", "d", nullable=True
    )
    graph.add_foreign_key("order_items", "order_id", "orders", "id", "e", "f")
    return graph


def aggregation(sql: str, columns: tuple[str, ...], sentence: str) -> Candidate:
    """Return an aggregation candidate with this SQL and output columns."""
    return Candidate(
        candidate_id="shop/g1/r:orders",
        sentence=sentence,
        sql_template=sql,
        slots=(),
        tree_key="shop",
        shape_id="shop/g1",
        output_columns=columns,
    )


ORDERS_WITH_COMPLAINTS = aggregation(
    f'SELECT {COUNT} AS "count_orders"\n{ORDERS_FROM}\n{LEFT_COMPLAINTS}',
    ("count_orders",),
    "orders, with complaints received if any, number of orders.",
)
SUM_BY_COUNTRY = aggregation(
    f'SELECT "customer"."country", {SUM} AS "agg1"\n{ORDERS_FROM}\n'
    f'{JOIN_CUSTOMER}\nGROUP BY "customer"."country"',
    ("customer.country", "agg1"),
    "customer placed orders, total of total amount, by country.",
)
COUNT_BY_COUNTRY = dataclasses.replace(
    SUM_BY_COUNTRY,
    sql_template=SUM_BY_COUNTRY.sql_template.replace(
        f'{SUM} AS "agg1"', f'{COUNT} AS "count_orders"'
    ),
    output_columns=("customer.country", "count_orders"),
)
OPERATOR = RatioOperator(shop_graph())


def ratio_parameters(question: str) -> dict[str, object]:
    """Return the question's ratio hint (or its "%" hint) with the question."""
    hints = [h for h in read_hints(question) if h.operator == "ratio"]
    hint = hints[0] if hints else percent_hint(question)
    return {"hint": hint, "question": question}


def make_hint(percent: object, start: int = 0) -> Hint:
    """Return a ratio hint with this percent value on the word "share"."""
    words = (MatchedWords("share", start, start + 5),)
    return Hint("ratio", MappingProxyType({"percent": percent}), words, "test")


def test_percentage_of_orders_with_a_complaint_counts_matched_orders() -> None:
    parameters = ratio_parameters("percentage of orders that got a complaint")
    ratio, values = OPERATOR.apply_with_values(ORDERS_WITH_COMPLAINTS, parameters)
    assert ratio.sql_template.split("\n") == [
        f'SELECT 100.0 * {COUNT} FILTER (WHERE "complaints"."id" IS NOT NULL) '
        f'/ NULLIF({COUNT}, 0) AS "percentage"',
        ORDERS_FROM,
        LEFT_COMPLAINTS,
    ]
    assert ratio.output_columns == ("percentage",)
    assert ratio.sentence == (
        "orders, with complaints received if any, number of orders, "
        "percentage of orders with complaints."
    )
    assert ratio.candidate_id == "shop/g1/r:orders+ratio"
    assert values == {} and ratio.slots == ()


def test_a_ratio_without_percent_is_a_numeric_fraction() -> None:
    parameters = ratio_parameters("ratio of orders with complaints")
    ratio = OPERATOR.apply(ORDERS_WITH_COMPLAINTS, parameters)
    assert ratio.sql_template.startswith(
        f'SELECT CAST({COUNT} FILTER (WHERE "complaints"."id" IS NOT NULL) '
        f'AS numeric) / NULLIF({COUNT}, 0) AS "ratio"'
    )
    assert ratio.output_columns == ("ratio",)
    assert ratio.sentence.endswith(", share of orders with complaints.")


def test_a_percent_sign_asks_for_a_percentage() -> None:
    parameters = ratio_parameters("what % of orders got a complaint")
    assert parameters["hint"] == percent_hint("what % of orders got a complaint")
    ratio = OPERATOR.apply(ORDERS_WITH_COMPLAINTS, parameters)
    assert ratio.sql_template.startswith("SELECT 100.0 * ")
    shared = {"hint": make_hint(False), "question": "share of orders in % by country"}
    assert OPERATOR.apply(COUNT_BY_COUNTRY, shared).output_columns[1] == "percentage"


def test_share_of_total_amount_by_country_divides_by_the_sum_over_groups() -> None:
    parameters = ratio_parameters("share of total amount by country")
    ratio = OPERATOR.apply(SUM_BY_COUNTRY, parameters)
    assert ratio.sql_template.split("\n")[0] == (
        f'SELECT "customer"."country", CAST({SUM} AS numeric) / '
        f'NULLIF(SUM({SUM}) OVER (), 0) AS "ratio"'
    )
    assert ratio.sql_template.split("\n")[1:] == (
        SUM_BY_COUNTRY.sql_template.split("\n")[1:]
    )
    assert ratio.output_columns == ("customer.country", "ratio")
    assert ratio.sentence == (
        "customer placed orders, total of total amount, by country, "
        "share of total amount by country."
    )


def test_percentage_of_orders_per_country_shares_a_count() -> None:
    parameters = ratio_parameters("percentage of orders per country")
    ratio = OPERATOR.apply(COUNT_BY_COUNTRY, parameters)
    assert ratio.sql_template.split("\n")[0] == (
        f'SELECT "customer"."country", 100.0 * {COUNT} / '
        f'NULLIF(SUM({COUNT}) OVER (), 0) AS "percentage"'
    )
    assert ratio.sentence.endswith(", percentage of number of orders by country.")


def test_the_filled_ratio_has_no_percent_sign_or_parameters() -> None:
    for candidate, question in (
        (ORDERS_WITH_COMPLAINTS, "percentage of orders with a complaint"),
        (SUM_BY_COUNTRY, "percentage of total amount by country"),
    ):
        filled = fill_candidate(OPERATOR.apply(candidate, ratio_parameters(question)))
        assert "%" not in filled.sql and not filled.parameters
        assert "NULLIF(" in filled.sql


def test_the_registry_applies_the_ratio() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    parameters = ratio_parameters("share of total amount by country")
    ratio = registry.apply_if_applicable("ratio", SUM_BY_COUNTRY, parameters)
    assert ratio is not None and ratio.output_columns[-1] == "ratio"


def test_input_candidate_is_unchanged() -> None:
    before = dataclasses.replace(SUM_BY_COUNTRY)
    OPERATOR.apply(SUM_BY_COUNTRY, ratio_parameters("share of total amount by country"))
    assert SUM_BY_COUNTRY == before


def test_ratio_expression_guards_the_denominator_and_stays_numeric() -> None:
    assert ratio_expression("a", "b", True) == "100.0 * a / NULLIF(b, 0)"
    assert ratio_expression("a", "b", False) == "CAST(a AS numeric) / NULLIF(b, 0)"


@pytest.mark.parametrize(
    ("numerator", "denominator", "percent"),
    [("a", "b", 1), ("a", "b", None), ("", "b", True), ("a", " ", False)],
)
def test_ratio_expression_refuses_bad_parts(
    numerator: str, denominator: str, percent: object
) -> None:
    with pytest.raises(OperatorError):
        ratio_expression(numerator, denominator, percent)  # type: ignore[arg-type]


def test_replace_select_item_keeps_the_other_items_and_lines() -> None:
    sql = 'SELECT "a"."x", COUNT(DISTINCT "a"."y") AS "c"\nFROM "s"."a" AS "a"'
    assert replace_select_item(sql, 1, "1 AS z") == (
        'SELECT "a"."x", 1 AS z\nFROM "s"."a" AS "a"'
    )
    for bad_sql, index in ((sql, 2), (sql, -1), ("WITH x AS (", 0)):
        with pytest.raises(OperatorError):
            replace_select_item(bad_sql, index, "1")


def test_wants_percent_reads_the_hint_and_the_percent_sign() -> None:
    assert wants_percent(make_hint(True), "share of orders") is True
    assert wants_percent(make_hint(False), "share of orders") is False
    assert wants_percent(make_hint(False), "share of orders in %") is True
    assert wants_percent(make_hint("yes"), "share of orders") is None
    assert wants_percent(make_hint(1), "share of orders") is None


def test_percent_hint_only_for_a_percent_sign() -> None:
    hint = percent_hint("what % of orders")
    assert hint is not None and hint.operator == "ratio"
    assert hint.words == (MatchedWords("%", 5, 6),)
    assert dict(hint.parameters) == {"percent": True}
    assert percent_hint("what share of orders") is None
    assert percent_hint(None) is None and percent_hint(5) is None


def test_grouping_words_and_plurals() -> None:
    assert plural("country") == "countries" and plural("day") == "days"
    assert plural("orders") == "orders" and plural("customer") == "customers"
    assert says_by("share of amount across countries", ("country",))
    assert says_by("share of amount for each customer", ("customer",))
    assert not says_by("share of amount of the country", ("country",))
    assert not says_by("share of amount by countryside", ("country",))
