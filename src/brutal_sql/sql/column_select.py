"""A join tree's SELECT narrowed to chosen columns, e.g. an attribute variant's.

``build_join_sql`` selects every column of every output table. A sentence
variant names only some columns (see ``sentences.attributes``), so its SQL
selects exactly those, as alias.column in the given order, with the same
FROM, JOIN and WHERE lines. A derived node's COUNT joined with LEFT reads
COALESCE(..., 0), as in build_join_sql.
"""

from collections.abc import Sequence

from brutal_sql.graph import Graph, JoinTree, TableColumn, output_tables
from brutal_sql.sql.join_builder import SqlBuildError, build_from_lines
from brutal_sql.sql.zero_fill import select_expression, zero_filled_columns


def build_join_sql_for_columns(
    graph: Graph, tree: JoinTree, columns: Sequence[TableColumn]
) -> str:
    """Return the SELECT for tree that selects exactly columns, in order.

    The tree is checked against the graph as in build_join_sql. Raises
    SqlBuildError for no columns, a repeated column, a column that is not a
    TableColumn, or a column that is not in an output table of the tree (a
    table inside an ANTI or SEMI branch is not one).
    """
    from_lines = build_from_lines(graph, tree)
    _require_columns(graph, tree, columns)
    zero_filled = zero_filled_columns(graph, tree)
    selected = ", ".join(select_expression(column, zero_filled) for column in columns)
    return "\n".join([f"SELECT {selected}", *from_lines])


def _require_columns(graph: Graph, tree: JoinTree, columns: object) -> None:
    """Raise SqlBuildError unless columns are distinct output table columns."""
    if isinstance(columns, (str, bytes)) or not isinstance(columns, Sequence):
        raise SqlBuildError(f"columns must be a sequence, got {columns!r}")
    if not columns:
        raise SqlBuildError("columns must name at least one column")
    if len(set(columns)) != len(columns):
        raise SqlBuildError(f"columns repeat a column: {list(columns)!r}")
    outputs = set(output_tables(tree))
    for column in columns:
        _require_output_column(graph, outputs, column)


def _require_output_column(graph: Graph, outputs: set[str], column: object) -> None:
    """Raise SqlBuildError unless column is a column of one of the outputs."""
    if not isinstance(column, TableColumn):
        raise SqlBuildError(f"not a TableColumn: {column!r}")
    if column.table not in outputs:
        raise SqlBuildError(
            f"column {str(column)!r} is not in an output table of the tree "
            f"{sorted(outputs)!r}"
        )
    if not graph.get_node(column.table).has_attribute(column.column):
        raise SqlBuildError(f"table {column.table!r} has no column {column.column!r}")
