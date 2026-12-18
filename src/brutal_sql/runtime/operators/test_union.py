"""Tests for the UNION operator (ANT-104), on hand-written candidates."""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime import read_hints
from brutal_sql.runtime.hints import Hint
from brutal_sql.runtime.operators import UnionOperator, union_sentence

KEY, CATEGORY, DATE = ColumnRole.KEY, ColumnRole.CATEGORY, ColumnRole.DATE
TABLE_COLUMNS = {
    "customer": {"id": KEY, "name": CATEGORY},
    "orders": {"id": KEY, "customer_id": KEY, "ordered_at": DATE},
    "complaints": {"id": KEY, "customer_id": KEY, "order_id": KEY},
    "order_items": {"id": KEY, "order_id": KEY},
}
"""Each table's columns and roles; "id" is every table's primary key."""
QUESTION = "Customers who placed an order or made a complaint"
CUSTOMER_FROM = 'FROM "shop"."customer" AS "customer"'
ORDERS_FROM = 'FROM "shop"."orders" AS "orders"'
ORDERS_EXISTS = (
    '(SELECT 1 FROM "shop"."orders" AS "orders" '
    'WHERE "orders"."customer_id" = "customer"."id")'
)
COMPLAINTS_EXISTS = (
    '(SELECT 1 FROM "shop"."complaints" AS "complaints" '
    'WHERE "complaints"."customer_id" = "customer"."id")'
)


def shop_graph() -> Graph:
    """Return customer, orders, complaints and order_items, linked."""
    nodes = [
        EntityNode(
            table,
            [EntityAttribute(name, name, role) for name, role in columns.items()],
            primary_key=("id",),
        )
        for table, columns in TABLE_COLUMNS.items()
    ]
    graph = Graph("shop", nodes)
    graph.add_foreign_key("orders", "customer_id", "customer", "id", "by", "placed")
    graph.add_foreign_key("complaints", "customer_id", "customer", "id", "by", "filed")
    graph.add_foreign_key("complaints", "order_id", "orders", "id", "on", "got")
    graph.add_foreign_key("order_items", "order_id", "orders", "id", "in", "has")
    return graph


OPERATOR = UnionOperator(shop_graph())


def rooted(
    where: str,
    sentence: str,
    columns: tuple[str, ...] = ("id",),
    name: str = "a",
    root: str = "customer",
) -> Candidate:
    """Return a candidate of root rows with this WHERE line and columns."""
    select = ", ".join(f'"{root}"."{column}"' for column in columns)
    from_line = CUSTOMER_FROM if root == "customer" else ORDERS_FROM
    lines = [f"SELECT {select}", from_line] + ([where] if where else [])
    return Candidate(
        candidate_id=f"{root}+{name}/v0/r:{root}",
        sentence=sentence,
        sql_template="\n".join(lines),
        slots=(),
        tree_key=f"{root}+{name}",
        shape_id="",
        output_columns=tuple(f"{root}.{column}" for column in columns),
    )


WITH_ORDERS = rooted(f"WHERE EXISTS {ORDERS_EXISTS}", "customer who placed orders.")
WITH_COMPLAINTS = rooted(
    f"WHERE EXISTS {COMPLAINTS_EXISTS}", "customer who filed complaints.", name="c"
)
WITHOUT_COMPLAINTS = rooted(
    f"WHERE NOT EXISTS {COMPLAINTS_EXISTS}", "customer not filed complaints.", name="n"
)


def union_hint(question: str) -> Hint:
    """Return the question's union hint."""
    return next(h for h in read_hints(question) if h.operator == "union")


def union_parameters(other: Candidate, question: str = QUESTION) -> dict[str, object]:
    """Return the question's union hint with the question and the other candidate."""
    return {"other": other, "hint": union_hint(question), "question": question}


def test_customers_with_an_order_or_a_complaint_take_the_union_of_both() -> None:
    union = OPERATOR.apply(WITH_ORDERS, union_parameters(WITH_COMPLAINTS))
    first, second = WITH_ORDERS.sql_template, WITH_COMPLAINTS.sql_template
    assert union.sql_template == f"{first}\nUNION\n{second}"
    assert union.sentence == (
        "customer who placed orders or customer who filed complaints."
    )
    assert union.output_columns == ("customer.id",)
    assert union.slots == () and union.value_slots == ()
    assert union.candidate_id.startswith(WITH_ORDERS.candidate_id + "+union:")


def test_apply_with_values_binds_no_value() -> None:
    parameters = union_parameters(WITH_COMPLAINTS)
    assert OPERATOR.apply_with_values(WITH_ORDERS, parameters)[1] == {}


def test_the_same_first_candidate_with_two_others_gets_two_ids() -> None:
    question = "Customers who placed an order or did not make a complaint"
    one = OPERATOR.apply(WITH_ORDERS, union_parameters(WITH_COMPLAINTS))
    two = OPERATOR.apply(WITH_ORDERS, union_parameters(WITHOUT_COMPLAINTS, question))
    assert one.candidate_id != two.candidate_id


def test_a_negated_second_part_takes_the_not_exists_candidate() -> None:
    question = "Customers who placed an order or never made a complaint"
    assert OPERATOR.applies_to(
        WITH_ORDERS, union_parameters(WITHOUT_COMPLAINTS, question)
    )
    assert not OPERATOR.applies_to(
        WITH_ORDERS, union_parameters(WITH_COMPLAINTS, question)
    )


def test_an_unnegated_second_part_refuses_the_not_exists_candidate() -> None:
    assert not OPERATOR.applies_to(WITH_ORDERS, union_parameters(WITHOUT_COMPLAINTS))


def test_a_negated_first_part_means_neither_and_is_refused() -> None:
    question = "Customers who never placed an order or made a complaint"
    without_orders = rooted(f"WHERE NOT EXISTS {ORDERS_EXISTS}", "c.", name="w")
    for first in (WITH_ORDERS, without_orders):
        parameters = union_parameters(WITH_COMPLAINTS, question)
        assert not OPERATOR.applies_to(first, parameters)


def test_the_candidates_must_follow_the_order_of_the_parts() -> None:
    assert not OPERATOR.applies_to(WITH_COMPLAINTS, union_parameters(WITH_ORDERS))


def test_attributes_are_kept_when_both_candidates_select_them() -> None:
    columns = ("id", "name")
    first = rooted(f"WHERE EXISTS {ORDERS_EXISTS}", "c, with name.", columns)
    second = rooted(f"WHERE EXISTS {COMPLAINTS_EXISTS}", "c.", columns, "c")
    union = OPERATOR.apply(first, union_parameters(second))
    assert union.output_columns == ("customer.id", "customer.name")


def test_no_or_hint_builds_no_union() -> None:
    assert not OPERATOR.applies_to(WITH_ORDERS, {"other": WITH_COMPLAINTS})
    question = "Customers who placed an order and made a complaint"
    assert not [h for h in read_hints(question) if h.operator == "union"]


def test_no_other_candidate_builds_no_union() -> None:
    parameters = union_parameters(WITH_COMPLAINTS)
    del parameters["other"]
    assert not OPERATOR.applies_to(WITH_ORDERS, parameters)


def test_greater_than_or_equal_to_gives_no_union_hint() -> None:
    hints = read_hints("customers with more than or equal to 2 orders")
    assert "union" not in {hint.operator for hint in hints}


def test_candidates_with_different_roots_are_never_paired() -> None:
    orders = rooted(
        'WHERE EXISTS (SELECT 1 FROM "shop"."complaints" AS "complaints" '
        'WHERE "complaints"."order_id" = "orders"."id")',
        "orders who got complaints.",
        root="orders",
        name="o",
    )
    question = "Customers who placed an order or orders with a complaint"
    assert not OPERATOR.applies_to(WITH_ORDERS, union_parameters(orders, question))
    assert not OPERATOR.applies_to(orders, union_parameters(WITH_ORDERS, question))


def test_different_output_columns_are_not_paired() -> None:
    named = rooted(f"WHERE EXISTS {COMPLAINTS_EXISTS}", "c.", ("id", "name"), "c")
    assert not OPERATOR.applies_to(WITH_ORDERS, union_parameters(named))


def test_union_sentence_keeps_one_full_stop() -> None:
    assert union_sentence(WITH_ORDERS, WITH_COMPLAINTS).count(".") == 1
