"""Form 1 of compare_group on more fan-out shapes (ANT-120, review round 1).

Inner to-many joins, to-many joins deeper in a 4-table tree (LEFT and
inner), and trees whose measure table is not first are refused; to-one
joins in a 4-table tree, with the measure table first or not, still apply.
Uses the hand-built graph of test_compare_group_fan_out.py.
"""

from brutal_sql.candidates import Candidate
from brutal_sql.runtime.operators.compare_group_rules import rows_match_table
from brutal_sql.runtime.operators.test_compare_group import compare_group_parameters
from brutal_sql.runtime.operators.test_compare_group_fan_out import (
    GRAPH,
    JOIN_CUSTOMER,
    LEFT_ORDERS_BY_ORDER,
    OPERATOR,
    QUESTION,
    complaints_candidate,
)

ITEMS_QUESTION = "order items with quantity above average per order"
ITEM_COLUMNS = ("order_items.id", "order_items.order_id", "order_items.quantity")
COMPLAINT_COLUMNS = ("complaints.id", "complaints.customer_id", "complaints.refund")
ORDERS_BY_CUSTOMER = (
    'JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = "customer"."id"'
)
COMPLAINTS_BY_CUSTOMER = (
    'JOIN "shop"."complaints" AS "complaints" ON "complaints"."customer_id" = '
    '"customer"."id"'
)
ITEMS_BY_ORDER = (
    'JOIN "shop"."order_items" AS "order_items" ON "order_items"."order_id" = '
    '"orders"."id"'
)
ORDERS_OF_ITEM = (
    'JOIN "shop"."orders" AS "orders" ON "orders"."id" = "order_items"."order_id"'
)
CUSTOMER_OF_ORDER = (
    'JOIN "shop"."customer" AS "customer" ON "customer"."id" = '
    '"orders"."customer_id"'
)
PRODUCT_OF_ITEM = (
    'JOIN "shop"."products" AS "products" ON "products"."id" = '
    '"order_items"."product_id"'
)


def tree_candidate(columns: tuple[str, ...], first: str, *joins: str) -> Candidate:
    """Return a candidate selecting "table.column" columns, FROM first, with joins."""
    selected = ", ".join('"{0}"."{1}"'.format(*column.split(".")) for column in columns)
    lines = (f"SELECT {selected}", f'FROM "shop"."{first}" AS "{first}"') + joins
    return Candidate(
        candidate_id=f"{first}/j{len(joins)}",
        sentence="rows.",
        sql_template="\n".join(lines),
        slots=(),
        tree_key=first,
        shape_id="",
        output_columns=columns,
    )


def assert_refused(candidate: Candidate, table: str, question: str) -> None:
    """Assert the row check and form 1 both refuse the candidate."""
    assert rows_match_table(GRAPH, candidate, table) is False
    assert OPERATOR.applies_to(candidate, compare_group_parameters(question)) is False


def assert_applies(candidate: Candidate, table: str, question: str) -> None:
    """Assert the row check and form 1 both take the candidate."""
    assert rows_match_table(GRAPH, candidate, table) is True
    assert OPERATOR.applies_to(candidate, compare_group_parameters(question)) is True


def test_form_1_refuses_an_inner_to_many_join() -> None:
    candidate = complaints_candidate(JOIN_CUSTOMER, ORDERS_BY_CUSTOMER)
    assert_refused(candidate, "complaints", QUESTION)


def test_form_1_refuses_a_deeper_left_to_many_join_in_a_4_table_tree() -> None:
    left_items = "LEFT " + ITEMS_BY_ORDER
    candidate = complaints_candidate(JOIN_CUSTOMER, LEFT_ORDERS_BY_ORDER, left_items)
    assert_refused(candidate, "complaints", QUESTION)


def test_form_1_refuses_a_deeper_inner_to_many_join_in_a_4_table_tree() -> None:
    after_left = complaints_candidate(
        JOIN_CUSTOMER, LEFT_ORDERS_BY_ORDER, ITEMS_BY_ORDER
    )
    assert_refused(after_left, "complaints", QUESTION)
    inner_only = tree_candidate(
        ITEM_COLUMNS,
        "order_items",
        ORDERS_OF_ITEM,
        CUSTOMER_OF_ORDER,
        COMPLAINTS_BY_CUSTOMER,
    )
    assert_refused(inner_only, "order_items", ITEMS_QUESTION)


def test_form_1_refuses_a_fan_out_tree_whose_measure_table_is_not_first() -> None:
    candidate = tree_candidate(
        COMPLAINT_COLUMNS, "customer", ORDERS_BY_CUSTOMER, COMPLAINTS_BY_CUSTOMER
    )
    assert_refused(candidate, "complaints", QUESTION)


def test_form_1_applies_to_to_one_joins_in_a_4_table_tree() -> None:
    first = tree_candidate(
        ITEM_COLUMNS, "order_items", ORDERS_OF_ITEM, CUSTOMER_OF_ORDER, PRODUCT_OF_ITEM
    )
    assert_applies(first, "order_items", ITEMS_QUESTION)
    not_first = tree_candidate(
        ITEM_COLUMNS, "customer", ORDERS_BY_CUSTOMER, ITEMS_BY_ORDER, PRODUCT_OF_ITEM
    )
    assert_applies(not_first, "order_items", ITEMS_QUESTION)
    chosen = OPERATOR.choose(not_first, compare_group_parameters(ITEMS_QUESTION))
    assert chosen.item.name == "order_items.quantity"
    assert chosen.partition.item.name == "order_items.order_id"


def test_form_1_applies_when_the_measure_table_is_joined_to_one() -> None:
    candidate = tree_candidate(COMPLAINT_COLUMNS, "customer", COMPLAINTS_BY_CUSTOMER)
    assert_applies(candidate, "complaints", QUESTION)
