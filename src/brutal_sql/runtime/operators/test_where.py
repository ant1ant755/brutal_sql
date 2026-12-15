"""Tests for the WHERE operator (ANT-96), on a hand-built shop graph."""

from datetime import date

import pytest

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime import OperatorRegistry, extract_values
from brutal_sql.runtime.operators import WhereOperator
from brutal_sql.runtime.test_operator import MORE_THAN

ORDERS_FROM = 'FROM "shop"."orders" AS "orders"'


def shop_graph() -> Graph:
    """Return orders (with a status enum) and customer, roles set."""
    orders = EntityNode(
        "orders",
        [
            EntityAttribute("id", "id", ColumnRole.KEY),
            EntityAttribute("customer_id", "customer_id", ColumnRole.KEY),
            EntityAttribute(
                "status", "status", ColumnRole.CATEGORY, ("pending", "shipped")
            ),
            EntityAttribute("ordered_at", "ordered_at", ColumnRole.DATE),
            EntityAttribute("total_amount", "total_amount", ColumnRole.MEASURE),
            EntityAttribute("discount", "discount", ColumnRole.MEASURE),
        ],
        primary_key=("id",),
    )
    customer = EntityNode(
        "customer",
        [
            EntityAttribute("id", "id", ColumnRole.KEY),
            EntityAttribute("name", "name", ColumnRole.CATEGORY),
        ],
        primary_key=("id",),
    )
    return Graph("shop", [orders, customer])


def orders_candidate(*columns: str) -> Candidate:
    """Return a plain orders candidate selecting the given orders columns."""
    selected = ", ".join(f'"orders"."{column}"' for column in columns)
    return Candidate(
        candidate_id=f"orders[]/v{len(columns)}/r:orders",
        sentence="orders, with total amount.",
        sql_template=f"SELECT {selected}\n{ORDERS_FROM}",
        slots=(),
        tree_key="orders[]",
        shape_id="",
        output_columns=tuple(f"orders.{column}" for column in columns),
    )


COUNT_BY_CUSTOMER = Candidate(
    candidate_id="orders[]/g4/r:orders",
    sentence="orders, number of orders, by customer id.",
    sql_template='SELECT "orders"."customer_id", COUNT(DISTINCT "orders"."id") '
    f'AS "count_orders"\n{ORDERS_FROM}\nGROUP BY "orders"."customer_id"',
    slots=(),
    tree_key="orders[]",
    shape_id="orders[]/g4",
    output_columns=("orders.customer_id", "count_orders"),
)
AGG_BY_STATUS = Candidate(
    candidate_id="orders[]/g3/r:orders",
    sentence="orders, aggregate of total amount, by status.",
    sql_template='SELECT "orders"."status", {agg1}("orders"."total_amount") AS '
    f'"agg1"\n{ORDERS_FROM}\nGROUP BY "orders"."status"',
    slots=("agg1",),
    tree_key="orders[]",
    shape_id="orders[]/g3",
    output_columns=("orders.status", "agg1"),
)
FULL_ORDERS = orders_candidate("id", "status", "ordered_at", "total_amount")


def where_parameters(question: str, graph: Graph | None = None) -> dict:
    """Return the WHERE parameters of the question's first value."""
    graph = graph or shop_graph()
    return {"value": extract_values(question, graph)[0], "question": question}


def test_number_filter_on_a_measure_adds_where_and_binds_the_value() -> None:
    operator = WhereOperator(shop_graph())
    question = "orders with total amount more than 100"
    parameters = where_parameters(question)
    filtered = operator.apply(FULL_ORDERS, parameters)
    assert filtered.sql_template.endswith(
        '\nWHERE "orders"."total_amount" {op1} {value1}'
    )
    assert filtered.slots == ("value1",)
    assert filtered.value_slots[0].operators == (">",)
    assert filtered.sentence == (
        "orders, with total amount, with total amount greater than 100."
    )
    assert filtered.candidate_id == f"{FULL_ORDERS.candidate_id}+where"
    values = operator.bound_values(FULL_ORDERS, parameters)
    assert values == {"value1": 100}
    filled = fill_candidate(filtered, values=values)
    assert filled.sql.endswith('"orders"."total_amount" > %(value1)s')
    assert filled.parameters == {"value1": 100}
    assert "100" not in filled.sql


def test_count_orders_filter_becomes_having() -> None:
    operator = WhereOperator(shop_graph())
    parameters = where_parameters("customers with more than 2 orders")
    filtered = operator.apply(COUNT_BY_CUSTOMER, parameters)
    assert filtered.sql_template.split("\n")[-2:] == [
        'GROUP BY "orders"."customer_id"',
        'HAVING COUNT(DISTINCT "orders"."id") {op1} {value1}',
    ]
    assert "WHERE" not in filtered.sql_template
    assert filtered.sentence.endswith("with number of orders greater than 2.")
    assert operator.bound_values(COUNT_BY_CUSTOMER, parameters) == {"value1": 2}


def test_agg_filter_repeats_the_agg_slot_in_having() -> None:
    operator = WhereOperator(shop_graph())
    filtered = operator.apply(AGG_BY_STATUS, where_parameters("more than 50"))
    assert filtered.sql_template.endswith(
        '\nHAVING {agg1}("orders"."total_amount") {op1} {value1}'
    )
    filled = fill_candidate(filtered, {"agg1": "SUM"}, {"value1": 50})
    assert filled.sql.count('SUM("orders"."total_amount")') == 2


def test_group_column_filter_on_an_aggregation_goes_before_group_by() -> None:
    operator = WhereOperator(shop_graph())
    filtered = operator.apply(AGG_BY_STATUS, where_parameters("status pending"))
    assert filtered.sql_template.split("\n")[-2:] == [
        'WHERE "orders"."status" {op1} {value1}',
        'GROUP BY "orders"."status"',
    ]
    assert filtered.sentence.endswith("with status pending.")


def test_enum_value_binds_the_label_with_equals() -> None:
    operator = WhereOperator(shop_graph())
    parameters = where_parameters("orders with status PENDING")
    filtered = operator.apply(FULL_ORDERS, parameters)
    assert filtered.value_slots[0].operators == ("=",)
    values = operator.bound_values(FULL_ORDERS, parameters)
    filled = fill_candidate(filtered, values=values)
    assert filled.parameters == {"value1": "pending"}
    assert "pending" not in filled.sql


@pytest.mark.parametrize(
    ("question", "operators", "bound", "words"),
    [
        ("after March 2024", (">=",), [date(2024, 4, 1)], "after"),
        ("at least March 2024", (">=",), [date(2024, 3, 1)], "from"),
        ("before March 2024", ("<",), [date(2024, 3, 1)], "before"),
        ("at most March 2024", ("<",), [date(2024, 4, 1)], "up to"),
        ("in March 2024", (">=", "<"), [date(2024, 3, 1), date(2024, 4, 1)], "in"),
    ],
)
def test_date_comparisons_bind_the_right_end_of_the_range(
    question: str, operators: tuple, bound: list, words: str
) -> None:
    operator = WhereOperator(shop_graph())
    parameters = where_parameters(f"orders {question}")
    filtered = operator.apply(FULL_ORDERS, parameters)
    assert tuple(s.operators[0] for s in filtered.value_slots) == operators
    values = operator.bound_values(FULL_ORDERS, parameters)
    assert list(values.values()) == bound
    assert all(type(value) is date for value in values.values())
    assert filtered.sentence.endswith(f"on ordered at {words} March 2024.")


def test_date_without_comparison_gives_a_half_open_range() -> None:
    operator = WhereOperator(shop_graph())
    filtered = operator.apply(FULL_ORDERS, where_parameters("orders March 2024"))
    assert filtered.sql_template.endswith(
        'WHERE "orders"."ordered_at" {op1} {value1} '
        'AND "orders"."ordered_at" {op2} {value2}'
    )
    filled = fill_candidate(
        filtered, values={"value1": date(2024, 3, 1), "value2": date(2024, 4, 1)}
    )
    assert '>= %(value1)s AND "orders"."ordered_at" < %(value2)s' in filled.sql


def test_slots_are_numbered_after_existing_value_slots() -> None:
    graph = shop_graph()
    candidate = Candidate(
        candidate_id="orders[]/v9/r:orders",
        sentence="orders.",
        sql_template=f'SELECT "orders"."id", "orders"."total_amount"\n{ORDERS_FROM}'
        '\nWHERE EXISTS (SELECT 1 FROM x WHERE "x"."n" {op1} {value1})',
        slots=("value1",),
        tree_key="orders[]",
        shape_id="",
        output_columns=("orders.id", "orders.total_amount"),
        value_slots=MORE_THAN.value_slots,
    )
    operator = WhereOperator(graph)
    parameters = where_parameters("total amount at least 5", graph)
    filtered = operator.apply(candidate, parameters)
    assert filtered.slots == ("value1", "value2")
    assert filtered.sql_template.endswith(
        '{value1}) AND "orders"."total_amount" {op2} {value2}'
    )
    assert operator.bound_values(candidate, parameters) == {"value2": 5}
    filled = fill_candidate(filtered, values={"value1": 3, "value2": 5})
    assert filled.parameters == {"value1": 3, "value2": 5}


def test_the_column_named_nearest_to_the_value_wins() -> None:
    operator = WhereOperator(shop_graph())
    candidate = orders_candidate("id", "total_amount", "discount")
    question = "orders with total amount 10 and discount more than 2"
    values = extract_values(question, shop_graph())
    discount = {"value": values[1], "question": question}
    filtered = operator.apply(candidate, discount)
    assert '"orders"."discount" {op1} {value1}' in filtered.sql_template
    amount = {"value": values[0], "question": question}
    filtered = operator.apply(candidate, amount)
    assert '"orders"."total_amount" {op1} {value1}' in filtered.sql_template
    assert filtered.value_slots[0].operators == ("=",)


def test_without_a_question_the_first_fitting_column_is_used() -> None:
    operator = WhereOperator(shop_graph())
    candidate = orders_candidate("id", "discount", "total_amount")
    value = extract_values("more than 2", shop_graph())[0]
    filtered = operator.apply(candidate, {"value": value})
    assert '"orders"."discount" {op1} {value1}' in filtered.sql_template


def test_registry_applies_where_by_its_hint_name() -> None:
    registry = OperatorRegistry()
    registry.register(WhereOperator(shop_graph()))
    parameters = where_parameters("total amount more than 100")
    filtered = registry.apply_if_applicable("where", FULL_ORDERS, parameters)
    assert filtered is not None and filtered.slots == ("value1",)
    assert registry.applicable(FULL_ORDERS, {}) == ()


def test_input_candidate_is_unchanged() -> None:
    before = repr(FULL_ORDERS)
    WhereOperator(shop_graph()).apply(FULL_ORDERS, where_parameters("over 5"))
    assert repr(FULL_ORDERS) == before
