"""AGG slot sets: which measures of a join tree get a placeholder aggregate.

Rather than one candidate per function (SUM, AVG, MIN, MAX) per measure, each
chosen measure gets one AggSlot whose function stays a placeholder ({agg1})
until runtime, when the question picks it. COUNT is not a slot; it has its own
candidates (ANT-54, M2.05 COUNT candidates).
"""

from itertools import combinations

from brutal_sql.graph.aggregation_shape import AggSlot, TableColumn
from brutal_sql.graph.entity import ColumnRole
from brutal_sql.graph.group_by_sets import require_cap
from brutal_sql.graph.join_tree import JoinTree
from brutal_sql.graph.output_tables import output_tables
from brutal_sql.graph.schema_graph import Graph


def measure_columns(graph: Graph, tree: JoinTree) -> list[TableColumn]:
    """Return the measure columns of the tree's output tables, sorted.

    Raises JoinTreeError if tree is not a JoinTree.
    """
    return sorted(
        TableColumn(table, attribute.name)
        for table in output_tables(tree)
        for attribute in graph.get_node(table).attributes
        if attribute.role is ColumnRole.MEASURE
    )


def agg_slot_sets(
    graph: Graph, tree: JoinTree, max_aggs: int
) -> list[tuple[AggSlot, ...]]:
    """Return every set of 0 to max_aggs measure slots, in a stable order.

    Sets come by size, then by column names; the empty set comes first. In
    each set the slots are numbered agg1, agg2... in column order, so the same
    tree always gives the same ids. Raises GraphError if max_aggs is not an
    integer of at least 0.
    """
    require_cap(max_aggs, "max_aggs")
    columns = measure_columns(graph, tree)
    return [
        tuple(
            AggSlot(f"agg{number}", column.table, column.column)
            for number, column in enumerate(chosen, start=1)
        )
        for size in range(min(max_aggs, len(columns)) + 1)
        for chosen in combinations(columns, size)
    ]
