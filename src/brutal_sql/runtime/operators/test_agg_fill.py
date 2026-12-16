"""Tests for the AGG fill operator (ANT-97), on a hand-built shop graph."""

from brutal_sql.candidates import Candidate, fill_candidate
from brutal_sql.graph import ColumnRole, EntityAttribute, EntityNode, Graph
from brutal_sql.runtime import OperatorRegistry, extract_values
from brutal_sql.runtime.operators import AggFillOperator, WhereOperator

ITEMS_FROM = 'FROM "shop"."order_items" AS "order_items"'
ORDERS_FROM = 'FROM "shop"."orders" AS "orders"'


def attribute(name: str, role: ColumnRole) -> EntityAttribute:
    """Return an attribute whose readable name is its own name."""
    return EntityAttribute(name, name, role)


def node(name: str, measures: list[str], category: str) -> EntityNode:
    """Return a node with an id key, measure columns and one category."""
    attributes = [
        attribute("id", ColumnRole.KEY),
        *(attribute(measure, ColumnRole.MEASURE) for measure in measures),
        attribute(category, ColumnRole.CATEGORY),
    ]
    return EntityNode(name, attributes, primary_key=("id",))


def shop_graph() -> Graph:
    """Return order_items (price, quantity) and orders (total_amount)."""
    items = node("order_items", ["price", "quantity", "discount"], "category")
    return Graph("shop", [items, node("orders", ["total_amount"], "country")])


def items_candidate(*columns: str, grouped: bool = True) -> Candidate:
    """Return an order_items aggregation with one AGG slot per column."""
    slots = tuple(f"agg{number}" for number in range(1, len(columns) + 1))
    aggregates = [
        f'{{{slot}}}("order_items"."{column}") AS "{slot}"'
        for slot, column in zip(slots, columns)
    ]
    phrases = ", ".join(f"aggregate of {column}" for column in columns)
    group = ['"order_items"."category"'] if grouped else []
    lines = ["SELECT " + ", ".join([*group, *aggregates]), ITEMS_FROM]
    if grouped:
        lines.append('GROUP BY "order_items"."category"')
    return Candidate(
        candidate_id=f"order_items[]/g{len(columns)}{int(grouped)}/r:order_items",
        sentence=f"order items, {phrases}{', by category' if grouped else ''}.",
        sql_template="\n".join(lines),
        slots=slots,
        tree_key="order_items[]",
        shape_id=f"order_items[]/g{len(columns)}{int(grouped)}",
        output_columns=(*(["order_items.category"] if grouped else []), *slots),
    )


AMOUNT_BY_COUNTRY = Candidate(
    candidate_id="orders[]/g1/r:orders",
    sentence="orders, aggregate of total amount, by country.",
    sql_template='SELECT "orders"."country", {agg1}("orders"."total_amount") AS '
    f'"agg1"\n{ORDERS_FROM}\nGROUP BY "orders"."country"',
    slots=("agg1",),
    tree_key="orders[]",
    shape_id="orders[]/g1",
    output_columns=("orders.country", "agg1"),
)


def having_candidate() -> Candidate:
    """Return AMOUNT_BY_COUNTRY after WHERE added a HAVING on its slot."""
    question = "countries with total amount more than 100"
    value = extract_values(question, shop_graph())[0]
    parameters = {"value": value, "question": question}
    return WhereOperator(shop_graph()).apply(AMOUNT_BY_COUNTRY, parameters)


def fill(candidate: Candidate, question: str) -> Candidate:
    """Return the one version AGG fill gives for the question."""
    return AggFillOperator(shop_graph()).apply(candidate, {"question": question})


def test_total_amount_per_country_fills_sum() -> None:
    filled = fill(AMOUNT_BY_COUNTRY, "total amount per country")
    assert filled.sql_template.startswith(
        'SELECT "orders"."country", SUM("orders"."total_amount") AS "agg1"'
    )
    assert filled.slots == ()
    assert filled.candidate_id == "orders[]/g1/r:orders+agg_fill:sum"
    assert "{agg" not in fill_candidate(filled).sql


def test_average_price_and_total_quantity_fill_the_right_slots() -> None:
    filled = fill(
        items_candidate("price", "quantity"), "average price and total quantity"
    )
    assert 'AVG("order_items"."price") AS "agg1"' in filled.sql_template
    assert 'SUM("order_items"."quantity") AS "agg2"' in filled.sql_template
    assert filled.candidate_id.endswith("+agg_fill:avg_sum")


def test_slot_order_does_not_follow_question_order() -> None:
    filled = fill(
        items_candidate("price", "quantity"), "total quantity and average price"
    )
    assert 'AVG("order_items"."price")' in filled.sql_template
    assert 'SUM("order_items"."quantity")' in filled.sql_template


def test_average_total_amount_prefers_the_hint_before_the_name() -> None:
    filled = fill(AMOUNT_BY_COUNTRY, "average total amount per country")
    assert 'AVG("orders"."total_amount")' in filled.sql_template


def test_no_hint_gives_4_versions_for_one_slot() -> None:
    versions = AggFillOperator(shop_graph()).versions(
        AMOUNT_BY_COUNTRY, {"question": "orders by country"}
    )
    assert [dict(version.functions) for version in versions] == [
        {"agg1": "SUM"},
        {"agg1": "AVG"},
        {"agg1": "MIN"},
        {"agg1": "MAX"},
    ]


def test_no_hint_gives_16_versions_for_two_slots() -> None:
    candidate = items_candidate("price", "quantity")
    built = AggFillOperator(shop_graph()).apply_all(candidate, {"question": "items"})
    assert len(built) == 16
    assert len({version.candidate_id for version, _ in built}) == 16
    assert all("{agg" not in version.sql_template for version, _ in built)
    assert built[1][1].variant == "sum_avg"


def test_one_hinted_and_one_unhinted_slot_give_4_versions() -> None:
    candidate = items_candidate("price", "quantity")
    versions = AggFillOperator(shop_graph()).versions(
        candidate, {"question": "average price and quantity of items"}
    )
    assert [dict(version.functions)["agg1"] for version in versions] == ["AVG"] * 4
    assert [v.variant for v in versions] == ["avg_sum", "avg_avg", "avg_min", "avg_max"]
    versions = AggFillOperator(shop_graph()).versions(
        candidate, {"question": "price and quantity", "hints": []}
    )
    assert len(versions) == 16


def test_which_customer_spent_the_most_gives_sum_and_an_order_hint() -> None:
    question = "which customer spent the most"
    operator = AggFillOperator(shop_graph())
    version, value = operator.versions(AMOUNT_BY_COUNTRY, {"question": question})
    assert dict(version.functions) == {"agg1": "SUM"}
    assert (dict(value.functions), value.order_hints) == ({"agg1": "MAX"}, ())
    (order,) = version.order_hints
    assert order.operator == "order_limit"
    assert dict(order.parameters) == {
        "direction": "DESC",
        "n": 1,
        "sort_column": "agg1",
    }
    assert order.matched_text == ("the most",)


def test_the_highest_total_amount_tries_max_first_then_ranking() -> None:
    operator = AggFillOperator(shop_graph())
    question = "which country has the highest total amount"
    value, ranking = operator.versions(AMOUNT_BY_COUNTRY, {"question": question})
    assert dict(value.functions) == {"agg1": "MAX"}
    assert value.order_hints == ()
    assert dict(ranking.functions) == {"agg1": "SUM"}
    assert dict(ranking.order_hints[0].parameters)["sort_column"] == "agg1"


def test_the_most_on_a_single_total_row_stays_max() -> None:
    candidate = items_candidate("quantity", grouped=False)
    operator = AggFillOperator(shop_graph())
    (version,) = operator.versions(candidate, {"question": "the most sold"})
    assert dict(version.functions) == {"agg1": "MAX"}


def test_rewritten_sentences_match_rule_3() -> None:
    operator = AggFillOperator(shop_graph())
    expected = {
        "SUM": "orders, total of total amount, by country.",
        "AVG": "orders, average of total amount, by country.",
        "MAX": "orders, highest total amount, by country.",
        "MIN": "orders, lowest total amount, by country.",
    }
    for function, sentence in expected.items():
        parameters = {"functions": {"agg1": function}}
        assert operator.apply(AMOUNT_BY_COUNTRY, parameters).sentence == sentence


def test_explicit_functions_pick_one_version() -> None:
    operator = AggFillOperator(shop_graph())
    parameters = {"question": "orders by country", "functions": {"agg1": "MIN"}}
    assert operator.applies_to(AMOUNT_BY_COUNTRY, parameters)
    filled = operator.apply(AMOUNT_BY_COUNTRY, parameters)
    assert 'MIN("orders"."total_amount")' in filled.sql_template


def test_registry_helper_applies_a_hinted_fill() -> None:
    registry = OperatorRegistry()
    registry.register(AggFillOperator(shop_graph()))
    question = {"question": "average total amount"}
    filled = registry.apply_if_applicable("agg_fill", AMOUNT_BY_COUNTRY, question)
    assert filled is not None and "AVG(" in filled.sql_template
    unhinted = {"question": "orders by country"}
    assert registry.apply_if_applicable("agg_fill", AMOUNT_BY_COUNTRY, unhinted) is None


def test_input_candidate_is_unchanged() -> None:
    before = AMOUNT_BY_COUNTRY.sql_template
    fill(AMOUNT_BY_COUNTRY, "total amount per country")
    assert AMOUNT_BY_COUNTRY.sql_template == before
    assert AMOUNT_BY_COUNTRY.slots == ("agg1",)


def test_fill_after_where_fills_the_having_slot_and_keeps_the_value_slot() -> None:
    candidate = having_candidate()
    filled = fill(candidate, "countries with average total amount more than 100")
    assert filled.sql_template.count('AVG("orders"."total_amount")') == 2
    assert filled.slots == ("value1",)
    assert filled.value_slots == candidate.value_slots
    query = fill_candidate(filled, values={"value1": 100})
    assert 'HAVING AVG("orders"."total_amount") > %(value1)s' in query.sql
