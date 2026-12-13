"""Names of a plain candidate's output columns, with zero-filled ones marked.

A plain candidate's output_columns read "table.column". A derived node's
COUNT joined with LEFT is selected as COALESCE(..., 0) (sql/zero_fill.py), so
its name carries a marker for the sentences (M4.10), which read it as "number
of S, including none":

    "orders_by_customer.count_orders (zero-filled)"

is_zero_filled tells a marked name apart and unmarked_column gives the plain
"table.column" back.
"""

from collections.abc import Sequence

from brutal_sql.candidates.model import CandidateError
from brutal_sql.graph import Graph, JoinTree, TableColumn
from brutal_sql.sql import zero_filled_columns

ZERO_FILLED_SUFFIX = " (zero-filled)"


def _require_name(name: object) -> str:
    """Return name unless it is not a non-blank string (CandidateError)."""
    if not isinstance(name, str) or not name.strip():
        raise CandidateError(f"column name must be a non-blank string, got {name!r}")
    return name


def mark_zero_filled(name: str) -> str:
    """Return name with the zero-filled marker added.

    Raises CandidateError for a name that is not a non-blank string or is
    already marked.
    """
    if is_zero_filled(name):
        raise CandidateError(f"column {name!r} is already marked zero-filled")
    return name + ZERO_FILLED_SUFFIX


def is_zero_filled(name: str) -> bool:
    """True when an output column name carries the zero-filled marker.

    Raises CandidateError for a name that is not a non-blank string.
    """
    return _require_name(name).endswith(ZERO_FILLED_SUFFIX)


def unmarked_column(name: str) -> str:
    """Return an output column name without the zero-filled marker, if any.

    Raises CandidateError for a name that is not a non-blank string.
    """
    return _require_name(name).removesuffix(ZERO_FILLED_SUFFIX)


def plain_output_columns(
    graph: Graph, tree: JoinTree, columns: Sequence[TableColumn]
) -> tuple[str, ...]:
    """Return "table.column" for each column, marking the zero-filled ones.

    A column is zero-filled when it is the COUNT of a derived node the tree
    joins with LEFT. Raises CandidateError if a column is not a TableColumn,
    and SqlBuildError if graph is not a Graph or tree is not a JoinTree.
    """
    zero_filled = zero_filled_columns(graph, tree)
    names = []
    for column in columns:
        if not isinstance(column, TableColumn):
            raise CandidateError(f"not a TableColumn: {column!r}")
        name = str(column)
        names.append(mark_zero_filled(name) if column in zero_filled else name)
    return tuple(names)
