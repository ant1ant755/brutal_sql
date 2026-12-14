"""Name the AGG slots of a tree's derived nodes apart (ANT-117).

Each derived node writes its AGG slots as {agg1}, {agg2}, ... in its own
subquery (derived_select.py). Two such nodes in one tree, or one node in an
aggregation that has its own {agg1}, would share a marker, and one
fill_agg_slots call would give them the same function. So the markers of a
tree's FROM, JOIN and EXISTS lines are numbered again, in SQL order, from a
first free number:

    customer JOIN (... {agg1}("orders"."total_amount") AS "agg1" ...)
             JOIN (... {agg2}("complaints"."refund") AS "agg1" ...)

Only the markers change. The column alias inside each subquery ("agg1")
is local to it, so the outer query still reads "orders_by_customer"."agg1".
A tree with one summary keeps {agg1}; a tree with no AGG slot is unchanged.
"""

import re
from collections.abc import Sequence

from brutal_sql.graph import Graph, JoinTree, derived_nodes_in
from brutal_sql.sql.identifiers import SqlBuildError

MARKER = re.compile(r"\{agg[1-9][0-9]*\}")


def number_derived_slots(
    graph: Graph, tree: JoinTree, lines: Sequence[str], first_slot: int = 1
) -> list[str]:
    """Return lines with their {aggN} markers numbered from first_slot on.

    lines are the tree's FROM, JOIN and EXISTS lines. Markers are numbered in
    the order they appear. Raises SqlBuildError if first_slot is not an int of
    at least 1, or if the lines hold another number of markers than the
    tree's derived nodes have AGG slots (a name that contains marker text).
    """
    if type(first_slot) is not int or first_slot < 1:
        raise SqlBuildError(f"first_slot must be an int of at least 1: {first_slot!r}")
    expected = derived_slot_count(graph, tree)
    found = sum(len(MARKER.findall(line)) for line in lines)
    if found != expected:
        raise SqlBuildError("a table or column name contains slot text like {agg1}")
    numbers = iter(range(first_slot, first_slot + expected))
    return [MARKER.sub(lambda _: f"{{agg{next(numbers)}}}", line) for line in lines]


def derived_slot_count(graph: Graph, tree: JoinTree) -> int:
    """Return how many AGG slots the derived nodes of tree have in all."""
    return sum(
        len(node.derived_from.agg_slots)
        for node in derived_nodes_in(graph, tree.tables)
    )
