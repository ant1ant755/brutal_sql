"""Count report for what M4 adds: derived nodes and the templates built on them.

On a graph extended with derived nodes (generate_derived_nodes) it counts:

* derived nodes, and recursive templates (two per mirror node, M4.11);
* per tree size, from find_all_join_variants: the trees holding a derived
  node, the aggregation shapes over those trees (M2.07), their value-slot
  variants (M4.09) and the M2.09 upper-bound estimate of those shapes.

It counts the whole space the generator explores, not only the trees
candidates are built on (candidate_trees drops duplicate filtering-summary
trees and, until M5, trees with AGG-slot summaries), so its Shapes column is
larger than the number of aggregation candidates built.

The aggregation report (aggregation_report.py) and the join report stay as
they are; this report sits next to them. It is not shown in the UI yet:
the app never builds a graph extended with derived nodes.
"""

from dataclasses import dataclass, field

from brutal_sql.flow.aggregation_shapes import generate_aggregation_shapes
from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.flow.size_estimate import shape_bound
from brutal_sql.graph import (
    Graph,
    GraphError,
    JoinTree,
    RecursiveDirection,
    has_derived_node,
    value_slot_variants,
)
from brutal_sql.graph.group_by_sets import require_cap
from brutal_sql.graph.join_subsets import require_max_tables

HEADERS = ("Tables", "Derived trees", "Shapes", "Value slots", "Estimate")


@dataclass
class DerivedCountRow:
    """Counts over the trees with a derived node, for one tree size."""

    tables: int
    derived_trees: int = 0
    shapes: int = 0
    value_slot_variants: int = 0
    estimate: int = 0

    def cells(self) -> tuple[int, ...]:
        """Return the row's numbers in HEADERS order."""
        return (
            self.tables,
            self.derived_trees,
            self.shapes,
            self.value_slot_variants,
            self.estimate,
        )


@dataclass(frozen=True)
class DerivedCountReport:
    """Derived nodes, recursive templates and one row per tree size."""

    derived_nodes: int
    recursive_templates: int
    rows: list[DerivedCountRow] = field(default_factory=list)


def count_derived_candidates(
    graph: Graph, max_tables: int, max_groupby: int, max_aggs: int
) -> DerivedCountReport:
    """Return the M4 counts of graph for trees of 1 to max_tables tables.

    Raises GraphError if graph is not a Graph, for a max_tables that is not a
    positive integer, or a cap that is not an integer of at least 0.
    """
    if not isinstance(graph, Graph):
        raise GraphError(f"not a Graph: {graph!r}")
    require_max_tables(max_tables)
    require_cap(max_groupby, "max_groupby")
    require_cap(max_aggs, "max_aggs")
    rows = {size: DerivedCountRow(size) for size in range(1, max_tables + 1)}
    for tree in find_all_join_variants(graph, max_tables):
        if has_derived_node(graph, tree):
            _add_tree(rows[len(tree.tables)], graph, tree, max_groupby, max_aggs)
    derived = sum(1 for node in graph.nodes if node.is_derived)
    mirrors = sum(1 for node in graph.nodes if node.is_mirror)
    recursive = mirrors * len(RecursiveDirection)
    return DerivedCountReport(derived, recursive, list(rows.values()))


def format_derived_counts(report: DerivedCountReport) -> str:
    """Return the report as plain text: two totals, then a table with "All"."""
    rows = list(report.rows)
    lines = [tuple(str(cell) for cell in row.cells()) for row in rows]
    totals = [sum(row.cells()[index] for row in rows) for index in range(1, 5)]
    lines.append(("All", *(str(total) for total in totals)))
    widths = [
        max(len(line[index]) for line in [HEADERS, *lines])
        for index in range(len(HEADERS))
    ]
    table = [
        "  ".join(cell.rjust(width) for cell, width in zip(line, widths))
        for line in [HEADERS, *lines]
    ]
    header = [
        f"Derived nodes: {report.derived_nodes}",
        f"Recursive templates: {report.recursive_templates}",
    ]
    return "\n".join(header + table)


def _add_tree(
    row: DerivedCountRow,
    graph: Graph,
    tree: JoinTree,
    max_groupby: int,
    max_aggs: int,
) -> None:
    """Add one derived tree's shapes, value slots and estimate to its row."""
    row.derived_trees += 1
    row.shapes += len(generate_aggregation_shapes(graph, tree, max_groupby, max_aggs))
    row.value_slot_variants += len(value_slot_variants(graph, tree))
    row.estimate += shape_bound(graph, tree, max_groupby, max_aggs)
