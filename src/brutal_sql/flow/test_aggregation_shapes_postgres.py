"""Definition of done for ANT-56 on joins_shop.

The reference list is built by a plain brute force over the graph's columns,
with the rules written out by hand, independent of the production modules.
Never skipped: start the database with `docker compose up -d`.
"""

from itertools import product

import pytest

from brutal_sql.db.connection_settings import ConnectionSettings
from brutal_sql.flow import (
    fetch_schema_graph,
    find_all_join_variants,
    generate_aggregation_shapes,
)
from brutal_sql.graph import (
    AggregationShape,
    Graph,
    find_spanning_trees,
    repeated_tables,
)

pytestmark = pytest.mark.postgres

Pair = tuple[str, str | None]
Row = tuple[tuple[Pair, ...], tuple[tuple[str, str, str], ...], tuple[Pair, ...]]


Column = tuple[str, str, str]


def shop_columns(graph: Graph) -> list[Column]:
    """Every (table, column, role) of customer and orders."""
    return [
        (table, attribute.name, attribute.role.value)
        for table in ("customer", "orders")
        for attribute in graph.get_node(table).attributes
    ]


def group_choices(columns: list[Column]) -> list[tuple[Pair, ...]]:
    """No group, or one key/category/date column other than the joining FK."""
    groupable = [
        (table, name)
        for table, name, role in columns
        if role in ("key", "category", "date")
        and (table, name) != ("orders", "customer_id")
    ]
    return [()] + [(column,) for column in groupable]


def item_choices(columns: list[Column]) -> list[tuple[tuple, tuple]]:
    """No item, one slot on an orders measure, or one distinct id count.

    customer rows repeat once per order, so only orders measures get a slot.
    """
    items: list[tuple[tuple, tuple]] = [((), ())]
    items += [
        ((("agg1", table, name),), ())
        for table, name, role in columns
        if role == "measure" and table == "orders"
    ]
    items += [((), ((table, "id"),)) for table in ("customer", "orders")]
    return items


def brute_force_shapes(graph: Graph) -> list[Row]:
    """customer JOIN orders, max_groupby 1, max_aggs 1, rules written by hand."""
    columns = shop_columns(graph)
    rows = []
    for group, (slots, counts) in product(
        group_choices(columns), item_choices(columns)
    ):
        if (group or slots or counts) and not set(group) & set(counts):
            rows.append((group, slots, counts))
    return sorted(rows)


def as_row(shape: AggregationShape) -> Row:
    """The shape as plain tuples, slot ids included, for comparison."""
    return (
        tuple((c.table, c.column) for c in shape.group_columns),
        tuple((s.slot_id, s.table, s.column) for s in shape.agg_slots),
        tuple((c.table, c.key_column) for c in shape.count_items),
    )


def test_customer_join_orders_matches_the_brute_force(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    tree = find_spanning_trees(graph, ["customer", "orders"])[0]
    named = generate_aggregation_shapes(graph, tree, 1, 1)
    expected = brute_force_shapes(graph)
    assert len(expected) == 21
    assert sorted(as_row(item.shape) for item in named) == expected
    assert len({item.shape_id for item in named}) == len(named)


def test_every_shape_on_every_tree_is_valid_and_safe(
    joins_shop_schema: ConnectionSettings,
) -> None:
    graph = fetch_schema_graph(joins_shop_schema)
    trees = find_all_join_variants(graph, 3)
    assert trees
    for tree in trees:
        repeated = set(repeated_tables(graph, tree))
        for item in generate_aggregation_shapes(graph, tree, 1, 2):
            assert not {slot.table for slot in item.shape.agg_slots} & repeated


def test_ids_are_stable_across_runs(joins_shop_schema: ConnectionSettings) -> None:
    def ids() -> list[str]:
        graph = fetch_schema_graph(joins_shop_schema)
        tree = find_spanning_trees(graph, ["customer", "orders"])[0]
        return [
            item.shape_id for item in generate_aggregation_shapes(graph, tree, 1, 1)
        ]

    assert ids() == ids()
