"""How many distinct join trees a schema gives, by size and by join type.

The early warning for an explosion before anything is built on top: one row
per number of tables, counting the distinct queries of find_all_join_variants.
A tree that mixes join types counts in each of its types. On a graph
extended with derived nodes, "With derived" counts the trees holding at least
one derived node; the text report shows that column only when it is not zero.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from brutal_sql.flow.join_trees import find_all_join_variants
from brutal_sql.graph import (
    DEFAULT_MAX_DERIVED_PER_TREE,
    Graph,
    JoinTree,
    JoinType,
    has_derived_node,
)

COLUMNS = ("n", "Total", "Inner only", "With LEFT", "With ANTI", "With SEMI")
DERIVED_COLUMN = "With derived"


@dataclass(frozen=True)
class JoinCountRow:
    """Counts for the join trees of one size (number of tables)."""

    tables: int
    total: int = 0
    inner_only: int = 0
    with_left: int = 0
    with_anti: int = 0
    with_semi: int = 0
    with_derived: int = 0


def count_join_trees(
    graph: Graph,
    max_tables: int,
    *,
    max_derived_per_tree: int = DEFAULT_MAX_DERIVED_PER_TREE,
) -> list[JoinCountRow]:
    """Return one row per size 1 to max_tables, counting distinct join trees.

    Raises GraphError for a max_tables that is not a positive integer or a
    max_derived_per_tree that is not an integer of at least 0.
    """
    trees = find_all_join_variants(
        graph, max_tables, max_derived_per_tree=max_derived_per_tree
    )
    return [
        _count_row(graph, size, [tree for tree in trees if len(tree.tables) == size])
        for size in range(1, max_tables + 1)
    ]


def format_join_counts(rows: Iterable[JoinCountRow]) -> str:
    """Return the rows as a plain-text table with a final "All" total line.

    The "With derived" column is added only when some row has derived trees.
    """
    rows = list(rows)
    with_derived = any(row.with_derived for row in rows)
    header = (*COLUMNS, DERIVED_COLUMN) if with_derived else COLUMNS
    lines = [_cells(row, with_derived) for row in rows]
    total = ("All", str(sum(row.total for row in rows)))
    lines.append(total + ("",) * (len(header) - len(total)))
    widths = [max(len(cell) for cell in column) for column in zip(header, *lines)]
    return "\n".join(
        "  ".join(cell.rjust(width) for cell, width in zip(line, widths)).rstrip()
        for line in [header, *lines]
    )


def _cells(row: JoinCountRow, with_derived: bool) -> tuple[str, ...]:
    """Return the text cells of one row, with the derived count if asked."""
    cells = (
        row.tables,
        row.total,
        row.inner_only,
        row.with_left,
        row.with_anti,
        row.with_semi,
    )
    cells = (*cells, row.with_derived) if with_derived else cells
    return tuple(str(cell) for cell in cells)


def _count_row(graph: Graph, size: int, trees: list[JoinTree]) -> JoinCountRow:
    """Count the trees of one size, by join type and with derived nodes."""
    types = [{edge.join_type for edge in tree.edges} for tree in trees]
    return JoinCountRow(
        tables=size,
        total=len(trees),
        inner_only=sum(1 for found in types if found <= {JoinType.INNER}),
        with_left=sum(1 for found in types if JoinType.LEFT in found),
        with_anti=sum(1 for found in types if JoinType.ANTI in found),
        with_semi=sum(1 for found in types if JoinType.SEMI in found),
        with_derived=sum(1 for tree in trees if has_derived_node(graph, tree)),
    )
