"""Tests for the compare-overall operator (ANT-100), on a hand-built graph."""

from types import MappingProxyType

from brutal_sql.candidates import fill_candidate
from brutal_sql.runtime import OperatorRegistry, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators import (
    CompareOverallOperator,
    OrderLimitOperator,
    WhereOperator,
    extreme_hint,
)
from brutal_sql.runtime.operators.test_order_limit import order_parameters
from brutal_sql.runtime.operators.test_where import (
    orders_candidate,
    shop_graph,
    where_parameters,
)

OPERATOR = CompareOverallOperator(shop_graph())
ORDERS = orders_candidate("id", "ordered_at", "total_amount")
TWO_MEASURES = orders_candidate("id", "total_amount", "discount")
OVERALL_AVG = '(SELECT AVG("overall"."total_amount") FROM "shop"."orders" AS "overall")'


def compare_parameters(question: str) -> dict[str, object]:
    """Return the compare_overall hint of the question, with the question."""
    hint = next(h for h in read_hints(question) if h.operator == "compare_overall")
    return {"hint": hint, "question": question}


def make_hint(**parameters: object) -> Hint:
    """Return a compare_overall hint with the given parameters."""
    words = (MatchedWords("above the average", 7, 24),)
    return Hint("compare_overall", MappingProxyType(parameters), words, "test")


def test_above_average_compares_with_the_overall_average() -> None:
    parameters = compare_parameters("orders above the average amount")
    compared, values = OPERATOR.apply_with_values(ORDERS, parameters)
    assert compared.sql_template.split("\n") == [
        'SELECT "orders"."id", "orders"."ordered_at", "orders"."total_amount"',
        'FROM "shop"."orders" AS "orders"',
        f'WHERE "orders"."total_amount" > {OVERALL_AVG}',
    ]
    assert compared.candidate_id == f"{ORDERS.candidate_id}+compare_overall"
    assert compared.sentence == (
        "orders, with total amount, with total amount above average."
    )
    assert values == {}
    assert compared.slots == () and compared.value_slots == ()
    assert compared.output_columns == ORDERS.output_columns


def test_below_average_uses_less_than() -> None:
    parameters = compare_parameters("orders with total amount below average")
    compared = OPERATOR.apply(ORDERS, parameters)
    assert compared.sql_template.endswith(
        f'WHERE "orders"."total_amount" < {OVERALL_AVG}'
    )
    assert compared.sentence.endswith("with total amount below average.")


def test_the_highest_compares_with_the_overall_maximum() -> None:
    question = "orders with the highest total amount"
    order = next(h for h in read_hints(question) if h.operator == "order_limit")
    parameters = {"hint": extreme_hint(order), "question": question}
    compared = OPERATOR.apply(ORDERS, parameters)
    assert compared.sql_template.endswith(
        '"orders"."total_amount" = (SELECT MAX("overall"."total_amount") '
        'FROM "shop"."orders" AS "overall")'
    )
    assert compared.sentence.endswith("with the highest total amount.")


def test_the_lowest_compares_with_the_overall_minimum() -> None:
    hint = make_hint(function="MIN", column="orders.total_amount")
    compared = OPERATOR.apply(ORDERS, {"hint": hint})
    assert "= (SELECT MIN(" in compared.sql_template
    assert compared.sentence.endswith("with the lowest total amount.")


def test_the_measure_named_nearest_the_hint_is_compared() -> None:
    parameters = compare_parameters("orders with discount above average")
    compared = OPERATOR.apply(TWO_MEASURES, parameters)
    assert 'WHERE "orders"."discount" > (SELECT AVG("overall"."discount")' in (
        compared.sql_template
    )
    assert compared.sentence.endswith("with discount above average.")


def test_the_hint_column_picks_the_measure() -> None:
    hint = make_hint(comparison="<", column="orders.discount")
    compared = OPERATOR.apply(TWO_MEASURES, {"hint": hint})
    assert 'WHERE "orders"."discount" < (SELECT AVG(' in compared.sql_template


def test_added_after_where_and_its_bound_values_are_kept() -> None:
    question = "orders with total amount more than 5 above the average"
    filtered, values = WhereOperator(shop_graph()).apply_with_values(
        ORDERS, where_parameters(question)
    )
    compared, added = OPERATOR.apply_with_values(filtered, compare_parameters(question))
    assert compared.sql_template.endswith(
        f'WHERE "orders"."total_amount" {{op1}} {{value1}} AND '
        f'"orders"."total_amount" > {OVERALL_AVG}'
    )
    assert added == {} and compared.value_slots == filtered.value_slots
    filled = fill_candidate(compared, values=values)
    assert filled.parameters == {"value1": 5}


def test_added_before_an_existing_order_by() -> None:
    question = "latest 2 orders above the average amount"
    ordered = OrderLimitOperator(shop_graph()).apply(ORDERS, order_parameters(question))
    compared = OPERATOR.apply(ordered, compare_parameters(question))
    lines = compared.sql_template.split("\n")
    assert lines[2] == f'WHERE "orders"."total_amount" > {OVERALL_AVG}'
    assert lines[3].startswith("ORDER BY ") and lines[4].startswith("FETCH FIRST")


def test_registry_applies_it_by_name() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    parameters = compare_parameters("orders above average amount")
    assert registry.applicable(ORDERS, parameters) == (OPERATOR,)
    found = registry.apply_if_applicable("compare_overall", ORDERS, parameters)
    assert found is not None and found.sql_template.endswith(OVERALL_AVG)
