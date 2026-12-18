"""Form 1 of compare_group refuses JOIN lines that repeat rows (ANT-120).

On a hand-built graph where complaints carry a measure (refund) and reach
orders to-one by complaints.order_id. The graph alone takes every tree
below as to-one from complaints; only the JOIN lines tell them apart.
"""

from brutal_sql.candidates import Candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime.operators import CompareGroupOperator
from brutal_sql.runtime.operators.compare_group_rules import rows_match_table
from brutal_sql.runtime.operators.group_sizes import reached_to_one
from brutal_sql.runtime.operators.sql_clauses import joined_tables
from brutal_sql.runtime.operators.test_compare_group import compare_group_parameters

KEY, MEASURE = ColumnRole.KEY, ColumnRole.MEASURE
TABLE_COLUMNS = {
    "customer": {"id": KEY, "country": ColumnRole.CATEGORY},
    "orders": {"id": KEY, "customer_id": KEY, "total_amount": MEASURE},
    "complaints": {
        "id": KEY,
        "customer_id": KEY,
        "order_id": KEY,
        "refund": MEASURE,
    },
    "order_items": {
        "id": KEY,
        "order_id": KEY,
        "product_id": KEY,
        "quantity": MEASURE,
    },
    "products": {"id": KEY, "category": ColumnRole.CATEGORY},
}
SELECT = 'SELECT "complaints"."id", "complaints"."customer_id", "complaints"."refund"'
FROM = 'FROM "shop"."complaints" AS "complaints"'
JOIN_CUSTOMER = (
    'JOIN "shop"."customer" AS "customer" ON "customer"."id" = '
    '"complaints"."customer_id"'
)
LEFT_ORDERS_BY_CUSTOMER = (
    'LEFT JOIN "shop"."orders" AS "orders" ON "orders"."customer_id" = '
    '"customer"."id"'
)
LEFT_ORDERS_BY_ORDER = (
    'LEFT JOIN "shop"."orders" AS "orders" ON "orders"."id" = '
    '"complaints"."order_id"'
)
QUESTION = "complaints with refund above average per customer"


def fan_out_graph() -> Graph:
    """Return customer, orders, complaints, order_items and products;
    complaints.order_id is the only nullable foreign key."""
    nodes = [
        EntityNode(
            table,
            [EntityAttribute(name, name, role) for name, role in columns.items()],
            primary_key=("id",),
        )
        for table, columns in TABLE_COLUMNS.items()
    ]
    graph = Graph("shop", nodes)
    graph.add_foreign_key("orders", "customer_id", "customer", "id", "a", "b")
    graph.add_foreign_key("complaints", "customer_id", "customer", "id", "c", "d")
    graph.add_foreign_key(
        "complaints", "order_id", "orders", "id", "e", "f", nullable=True
    )
    graph.add_foreign_key("order_items", "order_id", "orders", "id", "g", "h")
    graph.add_foreign_key("order_items", "product_id", "products", "id", "i", "j")
    return graph


def complaints_candidate(*joins: str) -> Candidate:
    """Return a complaints candidate with the given JOIN lines."""
    return Candidate(
        candidate_id=f"complaints/j{len(joins)}",
        sentence="complaints, with refund.",
        sql_template="\n".join((SELECT, FROM) + joins),
        slots=(),
        tree_key="complaints",
        shape_id="",
        output_columns=("complaints.id", "complaints.customer_id", "complaints.refund"),
    )


GRAPH = fan_out_graph()
OPERATOR = CompareGroupOperator(GRAPH)
FAN_OUT = complaints_candidate(JOIN_CUSTOMER, LEFT_ORDERS_BY_CUSTOMER)
TO_ONE = complaints_candidate(JOIN_CUSTOMER, LEFT_ORDERS_BY_ORDER)


def test_the_graph_alone_takes_the_fan_out_tree_as_to_one() -> None:
    tables = joined_tables(FAN_OUT.sql_template)
    assert reached_to_one(GRAPH, "complaints", tables) == tables


def test_form_1_refuses_the_ticket_example_tree() -> None:
    assert rows_match_table(GRAPH, FAN_OUT, "complaints") is False
    assert OPERATOR.applies_to(FAN_OUT, compare_group_parameters(QUESTION)) is False
    assert OPERATOR.choose(FAN_OUT, compare_group_parameters(QUESTION)) is None


def test_form_1_refuses_a_fan_out_join_before_a_to_one_one() -> None:
    reordered = complaints_candidate(LEFT_ORDERS_BY_CUSTOMER, JOIN_CUSTOMER)
    assert rows_match_table(GRAPH, reordered, "complaints") is False
    assert not OPERATOR.applies_to(reordered, compare_group_parameters(QUESTION))


def test_form_1_still_applies_to_to_one_joins() -> None:
    parameters = compare_group_parameters(QUESTION)
    for candidate in (complaints_candidate(), complaints_candidate(JOIN_CUSTOMER)):
        assert rows_match_table(GRAPH, candidate, "complaints") is True
        assert OPERATOR.applies_to(candidate, parameters) is True
    assert rows_match_table(GRAPH, TO_ONE, "complaints") is True
    assert OPERATOR.applies_to(TO_ONE, parameters) is True
    chosen = OPERATOR.choose(TO_ONE, parameters)
    assert chosen.item.name == "complaints.refund"
    assert chosen.partition.item.name == "complaints.customer_id"


def test_rows_match_table_refuses_the_wrong_row_table() -> None:
    assert rows_match_table(GRAPH, TO_ONE, "orders") is False
    assert rows_match_table(GRAPH, TO_ONE, "customer") is False
    assert rows_match_table(GRAPH, FAN_OUT, "customer") is False
