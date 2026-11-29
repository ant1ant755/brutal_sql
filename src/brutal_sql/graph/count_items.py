"""COUNT candidates: count each output table's distinct primary key.

COUNT applies to rows, not to measures, so it gets its own items rather than
an AGG slot: COUNT(DISTINCT orders.id) counts orders correctly even when a
join repeats order rows (see the fan-out check). Only tables with a one-column
primary key whose role is key get a count item (an annotation can give the
key another role). Agg slots and count items together are capped
at max_aggs per shape.
"""

from itertools import combinations

from brutal_sql.graph.agg_slots import agg_slot_sets
from brutal_sql.graph.aggregation_shape import AggSlot, CountItem
from brutal_sql.graph.entity import ColumnRole
from brutal_sql.graph.group_by_sets import require_cap
from brutal_sql.graph.join_tree import JoinTree
from brutal_sql.graph.output_tables import output_tables
from brutal_sql.graph.schema_graph import Graph

AggregateItems = tuple[tuple[AggSlot, ...], tuple[CountItem, ...]]


def count_items(graph: Graph, tree: JoinTree) -> list[CountItem]:
    """Return COUNT(DISTINCT t.pk) for each output table with a one-column key.

    The key column must have role key, as AggregationShape requires.

    Tables come in name order. Raises JoinTreeError if tree is not a JoinTree.
    """
    items = []
    for table in sorted(output_tables(tree)):
        node = graph.get_node(table)
        roles = {attribute.name: attribute.role for attribute in node.attributes}
        if len(node.primary_key) == 1 and roles[node.primary_key[0]] is ColumnRole.KEY:
            items.append(CountItem(table, node.primary_key[0]))
    return items


def count_item_sets(
    graph: Graph, tree: JoinTree, max_aggs: int
) -> list[tuple[CountItem, ...]]:
    """Return every set of 0 to max_aggs count items, by size then table name.

    Raises GraphError if max_aggs is not an integer of at least 0.
    """
    require_cap(max_aggs, "max_aggs")
    items = count_items(graph, tree)
    return [
        chosen
        for size in range(min(max_aggs, len(items)) + 1)
        for chosen in combinations(items, size)
    ]


def aggregate_item_sets(
    graph: Graph, tree: JoinTree, max_aggs: int
) -> list[AggregateItems]:
    """Return every (agg slots, count items) pair with at most max_aggs items.

    Pairs come by total size, then in agg slot set order, then in count set
    order; the first pair is ((), ()). Raises GraphError if max_aggs is not an
    integer of at least 0.
    """
    slot_sets = agg_slot_sets(graph, tree, max_aggs)
    count_sets = count_item_sets(graph, tree, max_aggs)
    return [
        (slots, counts)
        for total in range(max_aggs + 1)
        for slots in slot_sets
        for counts in count_sets
        if len(slots) + len(counts) == total
    ]
