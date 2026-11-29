"""Every aggregation shape of a join tree: GROUP BY sets x aggregate items.

A shape pairs a GROUP BY set (M2.03) with a set of AGG slots and distinct
counts (M2.04, M2.05) holding at most max_aggs items, after the fan-out
check (M2.06) has dropped AGG slots on repeated tables. The empty shape (no
group column, no item) is the plain join tree, already a candidate, so it is
left out, as is a group column that is also a distinct-count key. Shapes that
would fail AggregationShape validation are dropped by filtering their parts
first (group and slot columns by role, count keys by role key), so no
exception is caught; one raised here is a bug.
"""

from typing import NamedTuple

from brutal_sql.graph import (
    AggregationShape,
    AggSlot,
    CountItem,
    Graph,
    JoinTree,
    TableColumn,
    canonical_key,
    fan_out_safe_item_sets,
    group_by_sets,
)


class NamedShape(NamedTuple):
    """An aggregation shape with its stable id, `<tree key>/g<n>`."""

    shape_id: str
    shape: AggregationShape


def tree_key_text(tree: JoinTree) -> str:
    """Return the tree's canonical key as text, e.g. `customer+orders[fk:inner:]`.

    Raises JoinTreeError if tree is not a JoinTree.
    """
    key = canonical_key(tree)
    edges = ",".join(":".join(edge) for edge in key.edges)
    return f"{'+'.join(key.tables)}[{edges}]"


def generate_aggregation_shapes(
    graph: Graph, tree: JoinTree, max_groupby: int, max_aggs: int
) -> list[NamedShape]:
    """Return every valid aggregation shape of the tree, in a stable order.

    Shapes come by GROUP BY set, then by aggregate item set, numbered g1, g2...
    Raises GraphError if a cap is not an integer of at least 0, and
    JoinTreeError if tree is not a JoinTree.
    """
    key = tree_key_text(tree)
    item_sets = fan_out_safe_item_sets(graph, tree, max_aggs)
    shapes = []
    for groups in group_by_sets(graph, tree, max_groupby):
        for slots, counts in item_sets:
            if _is_wanted(groups, slots, counts):
                shape = AggregationShape(tree, groups, slots, counts, graph=graph)
                shapes.append(NamedShape(f"{key}/g{len(shapes) + 1}", shape))
    return shapes


def _is_wanted(
    groups: tuple[TableColumn, ...],
    slots: tuple[AggSlot, ...],
    counts: tuple[CountItem, ...],
) -> bool:
    """Leave out the empty shape and a group column that is also counted."""
    if not (groups or slots or counts):
        return False
    counted = {TableColumn(item.table, item.key_column) for item in counts}
    return not counted & set(groups)
