"""Tests for the previous-row and running-total operator (ANT-103), on a
hand-built shop graph: what it writes where it applies."""

from types import MappingProxyType

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime import OperatorRegistry, extract_values, read_hints
from brutal_sql.runtime.hints import Hint, MatchedWords
from brutal_sql.runtime.operators import WindowOperator, possessive_window_hint

KEY, DATE, MEASURE = ColumnRole.KEY, ColumnRole.DATE, ColumnRole.MEASURE
TABLE_COLUMNS = {
    "customer": {"id": KEY, "country": ColumnRole.CATEGORY},
    "orders": {
        "id": KEY,
        "customer_id": KEY,
        "ordered_at": DATE,
        "total_amount": MEASURE,
    },
    "order_items": {"id": KEY, "order_id": KEY, "quantity": MEASURE},
    "complaints": {"id": KEY, "order_id": KEY, "created_at": DATE},
}
"""Each table's columns and roles; "id" is every table's primary key."""
FROM = {table: f'FROM "shop"."{table}" AS "{table}"' for table in TABLE_COLUMNS}
JOIN_ORDERS = 'JOIN "shop"."orders" AS "orders" ON "orders"."id" = "{0}"."order_id"'
JOIN_CUSTOMER = (
    'JOIN "shop"."customer" AS "customer" ON "customer"."id" = "orders"."customer_id"'
)
PER_CUSTOMER = "orders with time since previous order per customer"


def shop_graph() -> Graph:
    """Return customer, orders, order_items and complaints, linked."""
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
    graph.add_foreign_key("order_items", "order_id", "orders", "id", "c", "d")
    graph.add_foreign_key(
        "complaints", "order_id", "orders", "id", "e", "f", nullable=True
    )
    return graph


def plain(columns: tuple[str, ...], *lines: str, sentence: str = "rows.") -> Candidate:
    """Return a plain candidate selecting "table.column" columns from lines."""
    selected = ", ".join('"{0}"."{1}"'.format(*column.split(".")) for column in columns)
    return Candidate(
        candidate_id=f"shop/v{len(columns)}",
        sentence=sentence,
        sql_template="\n".join((f"SELECT {selected}",) + lines),
        slots=(),
        tree_key="shop",
        shape_id="",
        output_columns=columns,
    )


ORDERS = plain(
    ("orders.id", "orders.customer_id", "orders.ordered_at", "orders.total_amount"),
    FROM["orders"],
    sentence="orders, on ordered at, with total amount.",
)
OPERATOR = WindowOperator(shop_graph())


def window_parameters(question: str, with_value: bool = False) -> dict:
    """Return the window hint of the question, the question and its value."""
    hint = next(h for h in read_hints(question) if h.operator == "window")
    parameters: dict = {"hint": hint, "question": question}
    if with_value:
        parameters["value"] = extract_values(question, shop_graph())[0]
    return parameters


def make_hint(text: str = "previous", **parameters: object) -> Hint:
    """Return a window hint on the words text at the start of the question."""
    words = (MatchedWords(text, 0, len(text)),)
    return Hint("window", MappingProxyType(parameters), words, "test")


def test_time_since_previous_order_per_customer_is_a_gap_in_days() -> None:
    windowed = OPERATOR.apply(ORDERS, window_parameters(PER_CUSTOMER))
    over = (
        'OVER (PARTITION BY "orders"."customer_id" ORDER BY "orders"."ordered_at" '
        'ASC NULLS LAST, "orders"."id" ASC)'
    )
    lines = windowed.sql_template.split("\n")
    assert lines[0] == "SELECT * FROM ("
    assert lines[1].endswith(
        'CASE WHEN "orders"."ordered_at" IS NOT NULL AND "orders"."customer_id" '
        'IS NOT NULL THEN (EXTRACT(EPOCH FROM "orders"."ordered_at") - EXTRACT('
        f'EPOCH FROM LAG("orders"."ordered_at") {over})) / 86400 END AS '
        '"days_since_previous"'
    )
    assert lines[2:] == [FROM["orders"], ') AS "windowed"']
    assert windowed.output_columns == ORDERS.output_columns + ("days_since_previous",)
    assert windowed.sentence == (
        "orders, on ordered at, with total amount, "
        "with time since previous order per customer."
    )
    assert windowed.candidate_id == f"{ORDERS.candidate_id}+window:previous"


def test_running_total_of_total_amount_per_customer_sums_up_to_the_row() -> None:
    question = "orders with running total of total amount per customer"
    windowed = OPERATOR.apply(ORDERS, window_parameters(question))
    assert (
        'THEN SUM("orders"."total_amount") OVER (PARTITION BY "orders"."customer_id" '
        'ORDER BY "orders"."ordered_at" ASC NULLS LAST, "orders"."id" ASC ROWS '
        'BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) END AS "running_total"'
    ) in windowed.sql_template
    assert windowed.sentence.endswith(
        "with running total of total amount per customer."
    )
    assert windowed.candidate_id.endswith("+window:running_total")


def test_change_in_a_measure_since_previous_order() -> None:
    question = "orders with change in total amount since previous order per customer"
    windowed = OPERATOR.apply(ORDERS, window_parameters(question))
    assert (
        'THEN "orders"."total_amount" - LAG("orders"."total_amount") OVER ('
    ) in windowed.sql_template
    assert '"change_since_previous"' in windowed.sql_template
    assert windowed.sentence.endswith(
        "with change in total amount since previous order per customer."
    )


def test_no_partition_word_gives_one_window_over_all_rows() -> None:
    question = "orders with running total of total amount"
    windowed = OPERATOR.apply(ORDERS, window_parameters(question))
    assert "PARTITION BY" not in windowed.sql_template
    assert 'CASE WHEN "orders"."ordered_at" IS NOT NULL THEN SUM(' in (
        windowed.sql_template
    )
    assert windowed.sentence.endswith("with running total of total amount.")


def test_one_word_of_the_measure_name_is_enough() -> None:
    question = "running total of order amount per customer"
    windowed = OPERATOR.apply(ORDERS, window_parameters(question))
    assert 'SUM("orders"."total_amount")' in windowed.sql_template


def test_n_days_since_previous_order_gets_the_plain_gap() -> None:
    question = "orders with more than 30 days since previous order per customer"
    plain_gap = OPERATOR.apply(ORDERS, window_parameters(PER_CUSTOMER))
    windowed, values = OPERATOR.apply_with_values(ORDERS, window_parameters(question))
    assert windowed.sql_template == plain_gap.sql_template
    assert "WHERE" not in windowed.sql_template and "30" not in windowed.sentence
    assert values == {}
    given_value = OPERATOR.apply_with_values(ORDERS, window_parameters(question, True))
    assert given_value == (windowed, {})


def test_a_running_total_filter_follows_the_window_words() -> None:
    question = "orders whose running total of total amount per customer is at most 9"
    parameters = window_parameters(question, with_value=True)
    windowed, values = OPERATOR.apply_with_values(ORDERS, parameters)
    assert windowed.sql_template.endswith('"running_total" {op1} {value1}')
    assert "9" not in windowed.sql_template
    assert windowed.value_slots[0].operators == ("<=",)
    assert values == {"value1": 9}
    assert windowed.candidate_id.endswith("+window:running_total_filtered")
    assert windowed.sentence.endswith("per customer, at most 9.")
    filled = fill_candidate(windowed, values=values)
    assert filled.sql.endswith('"running_total" <= %(value1)s')


def test_a_three_table_tree_orders_items_by_their_order_date() -> None:
    columns = ("order_items.id", "order_items.quantity", "orders.ordered_at")
    items = plain(
        columns + ("customer.id",),
        FROM["order_items"],
        JOIN_ORDERS.format("order_items"),
        JOIN_CUSTOMER,
    )
    question = "order items with running total of quantity per customer"
    windowed = OPERATOR.apply(items, window_parameters(question))
    assert (
        'SUM("order_items"."quantity") OVER (PARTITION BY "customer"."id" ORDER BY '
        '"orders"."ordered_at" ASC NULLS LAST, "order_items"."id" ASC ROWS'
    ) in windowed.sql_template


def test_the_previous_complaint_reads_complaints_beside_a_left_order() -> None:
    complaints = plain(
        ("complaints.id", "complaints.created_at", "orders.ordered_at"),
        FROM["complaints"],
        "LEFT " + JOIN_ORDERS.format("complaints"),
    )
    question = "complaints with time since previous complaint"
    windowed = OPERATOR.apply(complaints, window_parameters(question))
    assert 'LAG("complaints"."created_at") OVER (ORDER BY ' in windowed.sql_template
    assert windowed.sentence.endswith("with time since previous complaint.")


def test_the_customers_previous_order_partitions_by_customer() -> None:
    question = "days between each order and the customer's previous order"
    hint = possessive_window_hint(question)
    windowed = OPERATOR.apply(ORDERS, {"hint": hint, "question": question})
    assert 'PARTITION BY "orders"."customer_id"' in windowed.sql_template


def test_registry_applies_it_by_name() -> None:
    registry = OperatorRegistry()
    registry.register(OPERATOR)
    parameters = window_parameters(PER_CUSTOMER)
    assert registry.applicable(ORDERS, parameters) == (OPERATOR,)
    assert OPERATOR.applies_to(ORDERS, parameters)
