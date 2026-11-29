"""How many distinct join trees a schema gives, by size and by join type.

The early warning for an explosion before anything is built on top: one row
per number of tables, counting the distinct queries of find_all_join_variants.
A tree that mixes join types counts in each of its types.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.graph import Graph, JoinTree, JoinType

COLUMNS = ("n", "Total", "Inner only", "With LEFT", "With ANTI", "With SEMI")


@dataclass(frozen=True)
class JoinCountRow:
    """Counts for the join trees of one size (number of tables)."""

    tables: int
    total: int = 0
    inner_only: int = 0
    with_left: int = 0
    with_anti: int = 0
    with_semi: int = 0


def count_join_trees(graph: Graph, max_tables: int) -> list[JoinCountRow]:
    """Return one row per size 1 to max_tables, counting distinct join trees.

    Raises GraphError for a max_tables that is not a positive integer.
    """
    trees = find_all_join_variants(graph, max_tables)
    return [
        _count_row(size, [tree for tree in trees if len(tree.tables) == size])
        for size in range(1, max_tables + 1)
    ]


def format_join_counts(rows: Iterable[JoinCountRow]) -> str:
    """Return the rows as a plain-text table with a final "All" total line."""
    rows = list(rows)
    lines = [
        (
            str(row.tables),
            str(row.total),
            str(row.inner_only),
            str(row.with_left),
            str(row.with_anti),
            str(row.with_semi),
        )
        for row in rows
    ]
    lines.append(("All", str(sum(row.total for row in rows)), "", "", "", ""))
    widths = [max(len(cell) for cell in column) for column in zip(COLUMNS, *lines)]
    return "\n".join(
        "  ".join(cell.rjust(width) for cell, width in zip(line, widths)).rstrip()
        for line in [COLUMNS, *lines]
    )


def _count_row(size: int, trees: list[JoinTree]) -> JoinCountRow:
    """Count the trees of one size, by join type."""
    types = [{edge.join_type for edge in tree.edges} for tree in trees]
    return JoinCountRow(
        tables=size,
        total=len(trees),
        inner_only=sum(1 for found in types if found <= {JoinType.INNER}),
        with_left=sum(1 for found in types if JoinType.LEFT in found),
        with_anti=sum(1 for found in types if JoinType.ANTI in found),
        with_semi=sum(1 for found in types if JoinType.SEMI in found),
    )
