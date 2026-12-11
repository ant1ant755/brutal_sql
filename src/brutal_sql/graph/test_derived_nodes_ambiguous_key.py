"""generate_derived_nodes skips a key column with two foreign key targets."""

import pytest

from brutal_sql.graph import (
    EntityAttribute,
    EntityNode,
    Graph,
    GraphError,
    derived_key_target,
    derived_node_sources,
    generate_derived_nodes,
)
from brutal_sql.graph.test_derived_nodes import derived_names, shop_graph


def shop_with_ambiguous_customer_id() -> Graph:
    """shop_graph plus orders.customer_id -> vip.id beside -> customer.id."""
    graph = shop_graph()
    vip = EntityAttribute("id", "id")
    graph.add_node(EntityNode("vip", [vip], primary_key=("id",)))
    graph.add_foreign_key("orders", "customer_id", "vip", "id", "vip of", "has")
    return graph


def test_ambiguous_key_column_gets_no_node_and_others_still_do() -> None:
    extended = generate_derived_nodes(shop_with_ambiguous_customer_id(), 1)
    assert derived_names(extended) == ["lines_by_order__qty"]
    node = extended.get_node("lines_by_order__qty")
    assert derived_key_target(extended, node) == ("orders", "id")
    assert len(node.edges) == 1


def test_ambiguous_key_column_has_no_definition() -> None:
    sources = derived_node_sources(shop_with_ambiguous_customer_id(), 2)
    assert {source.key_column for source in sources} == {"order_id"}


def test_unambiguous_schema_still_gets_the_customer_nodes() -> None:
    names = derived_names(generate_derived_nodes(shop_graph(), 1))
    assert "orders_by_customer" in names


def test_generate_still_rejects_a_bad_max_aggs_on_that_schema() -> None:
    with pytest.raises(GraphError):
        generate_derived_nodes(shop_with_ambiguous_customer_id(), 0)
