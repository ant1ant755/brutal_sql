"""Count report for the aggregation layer, per join tree size.

For each tree size: how many aggregation shapes there are, how many have a
GROUP BY, an AGG slot or a COUNT (a shape can have several), and the M2.09
upper-bound estimate next to the real count.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from brutal_sql.flow.aggregation_shapes import NamedShape, generate_aggregation_shapes
from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.flow.size_estimate import shape_bound
from brutal_sql.graph import Graph, JoinTree
from brutal_sql.graph.group_by_sets import require_cap

HEADERS = ("Tables", "Shapes", "GROUP BY", "AGG slots", "COUNT", "Estimate")


@dataclass
class AggregationCountRow:
    """Aggregation shape counts and the size estimate for one tree size."""

    tables: int
    shapes: int = 0
    with_group_by: int = 0
    with_agg_slots: int = 0
    with_count: int = 0
    estimate: int = 0

    def cells(self) -> tuple[int, ...]:
        """Return the row's numbers in HEADERS order."""
        return (
            self.tables,
            self.shapes,
            self.with_group_by,
            self.with_agg_slots,
            self.with_count,
            self.estimate,
        )


def count_aggregation_shapes(
    graph: Graph, max_tables: int, max_groupby: int, max_aggs: int
) -> list[AggregationCountRow]:
    """Return one row per tree size 1 to max_tables with shape counts.

    Raises GraphError for a max_tables that is not a positive integer or a
    cap that is not an integer of at least 0.
    """
    require_cap(max_groupby, "max_groupby")
    require_cap(max_aggs, "max_aggs")
    trees = find_all_join_variants(graph, max_tables)
    rows = {size: AggregationCountRow(size) for size in range(1, max_tables + 1)}
    for tree in trees:
        row = rows[len(tree.tables)]
        _add_tree(row, graph, tree, max_groupby, max_aggs)
    return list(rows.values())


def format_aggregation_counts(rows: Iterable[AggregationCountRow]) -> str:
    """Return the rows as a plain-text table with a final "All" total line."""
    rows = list(rows)
    lines = [tuple(str(cell) for cell in row.cells()) for row in rows]
    totals = [sum(row.cells()[index] for row in rows) for index in range(1, 6)]
    lines.append(("All", *(str(total) for total in totals)))
    widths = [
        max(len(line[index]) for line in [HEADERS, *lines])
        for index in range(len(HEADERS))
    ]
    return "\n".join(
        "  ".join(cell.rjust(width) for cell, width in zip(line, widths))
        for line in [HEADERS, *lines]
    )


def _add_tree(
    row: AggregationCountRow,
    graph: Graph,
    tree: JoinTree,
    max_groupby: int,
    max_aggs: int,
) -> None:
    """Add one tree's shapes and estimate to its size's row."""
    shapes = generate_aggregation_shapes(graph, tree, max_groupby, max_aggs)
    row.shapes += len(shapes)
    row.with_group_by += _count(shapes, "group_columns")
    row.with_agg_slots += _count(shapes, "agg_slots")
    row.with_count += _count(shapes, "count_items")
    row.estimate += shape_bound(graph, tree, max_groupby, max_aggs)


def _count(shapes: list[NamedShape], part: str) -> int:
    """Return how many shapes have at least one item in the named part."""
    return sum(1 for named in shapes if getattr(named.shape, part))
