"""Tests for the compare-group operator's form 1 (ANT-101), on a hand-built graph."""

from types import MappingProxyType

from brutal_sql.runtime import OperatorRegistry, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators import CompareGroupOperator
from brutal_sql.runtime.operators.test_where import orders_candidate, shop_graph

OPERATOR = CompareGroupOperator(shop_graph())
ORDERS = orders_candidate("id", "customer_id", "total_amount")
TWO_MEASURES = orders_candidate("id", "customer_id", "total_amount", "discount")
ABOVE = "orders with total amount above average per customer"
WINDOW = (
    'AVG("orders"."total_amount") OVER (PARTITION BY "orders"."customer_id") '
    'AS "group_avg"'
)


def compare_group_parameters(question: str) -> dict[str, object]:
    """Return the compare_group hint of the question, with the question."""
    hint = next(h for h in read_hints(question) if h.operator == "compare_group")
    return {"hint": hint, "question": question}


def make_group_hint(**parameters: object) -> Hint:
    """Return a compare_group hint with the given parameters."""
    words = (MatchedWords("above average", 25, 38), MatchedWords("per x", 39, 44))
    return Hint("compare_group", MappingProxyType(parameters), words, "test")


def test_above_average_per_customer_wraps_with_a_window() -> None:
    compared, values = OPERATOR.apply_with_values(
        ORDERS, compare_group_parameters(ABOVE)
    )
    assert compared.sql_template.split("\n") == [
        "SELECT * FROM (",
        'SELECT "orders"."id", "orders"."customer_id", "orders"."total_amount", '
        + WINDOW,
        'FROM "shop"."orders" AS "orders"',
        'WHERE "orders"."customer_id" IS NOT NULL',
        ') AS "grouped"',
        'WHERE "grouped"."total_amount" > "grouped"."group_avg"',
    ]
    assert compared.candidate_id == f"{ORDERS.candidate_id}+compare_group"
    assert compared.sentence == (
        "orders, with total amount, with total amount above average per customer."
    )
    assert values == {} and compared.slots == () and compared.value_slots == ()
    assert compared.output_columns == ORDERS.output_columns + ("group_avg",)


def test_below_average_per_customer_uses_less_than() -> None:
    question = "orders with total amount below average for each customer"
    compared = OPERATOR.apply(ORDERS, compare_group_parameters(question))
    assert compared.sql_template.endswith(
        'WHERE "grouped"."total_amount" < "grouped"."group_avg"'
    )
    assert compared.sentence.endswith("total amount below average per customer.")


def test_a_word_of_the_measure_name_is_enough() -> None:
    question = "orders above the average amount for each customer"
    compared = OPERATOR.apply(ORDERS, compare_group_parameters(question))
    assert WINDOW in compared.sql_template


def test_the_measure_named_nearest_the_hint_is_compared() -> None:
    question = "orders with discount above average per customer"
    compared = OPERATOR.apply(TWO_MEASURES, compare_group_parameters(question))
    assert 'AVG("orders"."discount") OVER' in compared.sql_template
    assert compared.sql_template.endswith(
        '"grouped"."discount" > "grouped"."group_avg"'
    )
    assert compared.sentence.endswith("with discount above average per customer.")


def test_the_hint_column_picks_the_measure() -> None:
    hint = make_group_hint(
        comparison="<", function="AVG", partition="customer", column="orders.discount"
    )
    compared = OPERATOR.apply(TWO_MEASURES, {"hint": hint})
    assert 'AVG("orders"."discount") OVER' in compared.sql_template


def test_registry_applies_it_by_name() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    parameters = compare_group_parameters(ABOVE)
    assert registry.applicable(ORDERS, parameters) == (OPERATOR,)
    found = registry.apply_if_applicable("compare_group", ORDERS, parameters)
    assert found is not None and WINDOW in found.sql_template
